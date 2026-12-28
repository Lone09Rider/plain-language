/* The files, time and web packages. Included by plain.c: it is all one program.
   Each one behaves like its Python twin in plain_packages/. */

/* ------------------------------------------------------------------- files */

/* Where a file name points: beside the program, unless it is a full path. */
static const char *in_folder(const char *folder, const char *name)
{
    if (name[0] == '\\' || name[0] == '/' || (name[0] && name[1] == ':'))
        return name;
    return format("%s\\%s", folder, name);
}

static Value read_text(const char *folder, const char *name, int by_line, int line)
{
    size_t length = 0;
    char *text = slurp(in_folder(folder, name), &length);
    if (!text || strlen(text) != length
        || !MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text, -1, NULL, 0))
        fail(line, "I cannot read the file \"%s\".", name);
    if (starts(text, "\xEF\xBB\xBF"))
        text += 3;
    char *out = text;                  /* every kind of line ending becomes \n */
    for (const char *p = text; *p; p++) {
        if (*p == '\r') {
            *out++ = '\n';
            p += p[1] == '\n';
        } else {
            *out++ = *p;
        }
    }
    *out = 0;
    if (!by_line)
        return text_value(text);
    Group *rows = NEW(Group);
    Value nothing = {0};
    for (const char *p = text; *p;) {
        size_t size = strcspn(p, "\n\v\f");
        append(rows, to_value(copy_text(p, size)), nothing);
        p += size + (p[size] != 0);
    }
    return group_value(LIST, rows);
}

static void save_file(Statement *s, Scope *scope)
{
    Value content = evaluate(s->a, scope);
    const char *name = show(evaluate(s->b, scope));
    name = copy_text(name, strlen(name));
    Buffer rows = {0};
    put(&rows, "");
    int count = content.kind == LIST ? ((Group *)content.p)->count : 1;
    for (int i = 0; i < count; i++) {
        put(&rows, show(content.kind == LIST ? ((Group *)content.p)->items[i] : content));
        put(&rows, "\n");
    }
    FILE *file = _wfopen(to_wide(in_folder(s->home->folder, name)), L"w");   /* text mode */
    int good = file && fputs(rows.text, file) >= 0;
    if (file)
        good = !fclose(file) && good;
    if (!good)
        fail(s->line, "I cannot save the file \"%s\".", name);
}

/* -------------------------------------------------------------------- time */

static void wait_seconds(Statement *s, Scope *scope)
{
    Value seconds = evaluate(s->a, scope);
    if (seconds.kind == BIG)
        fail(s->line, "This number is too big.");
    if ((seconds.kind != WHOLE && seconds.kind != FRACTION) || seconds.n < 0)
        fail(s->line, "I can only wait a number of seconds, like 2.");
    fflush(stdout);
    for (double left = seconds.n * 1000; left >= 0.5;) {
        DWORD part = left > 1000000 ? 1000000 : (DWORD)(left + 0.5);
        Sleep(part);
        left -= part;
    }
}

static Value time_now(void)
{
    SYSTEMTIME now;
    GetLocalTime(&now);
    return text_value(format("%02d:%02d", now.wHour, now.wMinute));
}

static Value date_today(void)
{
    static const char *MONTHS[] = {"January", "February", "March", "April", "May", "June", "July",
                                   "August", "September", "October", "November", "December"};
    SYSTEMTIME now;
    GetLocalTime(&now);
    return text_value(format("%d %s %d", now.wDay, MONTHS[now.wMonth - 1], now.wYear));
}

static Value package_value(Node *node, Scope *scope)
{
    switch (node->op) {
    case E_CONTENTS:
    case E_LINES: {
        const char *name = show(evaluate(node->a, scope));
        return read_text(node->name, copy_text(name, strlen(name)), node->op == E_LINES,
                         node->line);
    }
    case E_EXISTS: {
        const char *name = show(evaluate(node->a, scope));
        DWORD found = GetFileAttributesW(to_wide(in_folder(node->name, name)));
        return answer(found != INVALID_FILE_ATTRIBUTES && !(found & FILE_ATTRIBUTE_DIRECTORY));
    }
    case E_CURRENT_TIME:
        return time_now();
    default: {                      /* today, unless the program has its own */
        Value *found = find(scope, "today");
        return found ? *found : date_today();
    }
    }
}

/* --------------------------------------------------------------------- web */

typedef struct { Block *body; Map loops; } Press;
typedef struct { const char **items; int count, room; } Texts;

typedef struct {
    Node *title;
    Block *body;
    Scope scope;            /* the values the page was made with */
    char token[33];         /* stops other websites pressing our buttons */
    Buffer *parts;          /* only while the page is being drawn */
    Press *buttons;
    int button_count, button_room;
    Texts inputs, said;     /* said: what the last pressed button said */
    const char *problem;
    int drawing;
} Site;

static Site *site;
static Texts *saying;       /* where 'say' goes while a page is working */
static Map loops;           /* the current item of each loop, for buttons */

static void looping(const char *name, Value value) { store(&loops, name, value); }

static void looped(const char *name)
{
    for (int i = 0; i < loops.count; i++)
        if (!strcmp(loops.names[i], name)) {
            loops.count--;
            loops.names[i] = loops.names[loops.count];
            loops.values[i] = loops.values[loops.count];
            return;
        }
}

/* An action has ended. Keep its values if the page was made inside it. */
static void done_with(Map *own)
{
    if (site && site->scope.own == own) {
        Map *kept = NEW(Map);
        *kept = *own;
        site->scope.own = kept;
        return;
    }
    free(own->names);
    free(own->values);
}

static void new_token(char *token)
{
    for (int i = 0; i < 4; i++) {
        unsigned int bits;
        if (rand_s(&bits))
            fail(0, "I cannot make a safe page on this computer.");
        snprintf(token + i * 8, 9, "%08x", bits);
    }
}

static void escaped(Buffer *out, const char *text)
{
    for (; *text; text++)
        if (*text == '&')
            put(out, "&amp;");
        else if (*text == '<')
            put(out, "&lt;");
        else if (*text == '>')
            put(out, "&gt;");
        else if (*text == '"')
            put(out, "&quot;");
        else if (*text == '\'')
            put(out, "&#x27;");
        else
            put_bytes(out, text, 1);
}

static void element(Buffer *out, const char *tag, const char *text)
{
    put(out, format("<%s>", tag));
    escaped(out, text);
    put(out, format("</%s>", tag));
}

static Site *drawing_site(const char *word, int line)
{
    if (!site || !site->parts)
        fail(line, "'%s' only works inside a page.", word);
    return site;
}

static void web_statement(Statement *s, Scope *scope)
{
    switch (s->type) {
    case S_PAGE:
        if (site)
            fail(s->line, "A program can have only one page.");
        site = NEW(Site);
        site->title = s->a;
        site->body = &s->body;
        site->scope = *scope;
        new_token(site->token);
        break;
    case S_SHOW: {
        Site *page = drawing_site(s->name, s->line);
        element(page->parts, strcmp(s->name, "heading") ? "p" : "h1",
                show(evaluate(s->a, scope)));
        break;
    }
    case S_BULLETS: {
        Site *page = drawing_site("bullets", s->line);
        Group *items = need_list(evaluate(s->a, scope), s->line);
        put(page->parts, "<ul>");
        for (int i = 0; i < items->count; i++)
            element(page->parts, "li", show(items->items[i]));
        put(page->parts, "</ul>");
        break;
    }
    case S_INPUT: {
        Site *page = drawing_site("input", s->line);
        if (!find(scope, s->name))
            store(scope->own, s->name, text_value(""));
        PUSH(page->inputs.items, page->inputs.count, page->inputs.room, s->name);
        put(page->parts, "<label>");
        escaped(page->parts, show(evaluate(s->a, scope)));
        put(page->parts, format("<input name=\"box_%s\" value=\"", s->name));
        escaped(page->parts, show(*find(scope, s->name)));
        put(page->parts, "\"></label>");
        break;
    }
    case S_BUTTON: {
        Site *page = drawing_site("button", s->line);
        put(page->parts, format("<button name=\"button\" value=\"%d\">", page->button_count));
        escaped(page->parts, show(evaluate(s->a, scope)));
        put(page->parts, "</button>");
        Press press = {&s->body, {0}};
        for (int i = 0; i < loops.count; i++)
            store(&press.loops, loops.names[i], loops.values[i]);
        PUSH(page->buttons, page->button_count, page->button_room, press);
        break;
    }
    }
}

static const char *describe(void)
{
    if (error_line)
        return format("Problem on line %d: %s", error_line, error_message);
    return format("Problem: %s", error_message);
}

static const char STYLE[] =
    "\n"
    ":root{--bg:#f4f1fb;--bg2:#fdeee4;--card:#fff;--soft:#f7f6fb;--fg:#1f2130;--line:#e6e3f0;--accent:#4f46e5;--accent2:#c026a8}\n"
    "@media (prefers-color-scheme:dark){:root{--bg:#12121a;--bg2:#1d1420;--card:#1b1c27;--soft:#232534;--fg:#eeedf5;--line:#33364a;--accent:#6d66f0;--accent2:#c93bb0}}\n"
    "*{box-sizing:border-box}\n"
    "body{margin:0;min-height:100vh;padding:32px 16px;background:linear-gradient(160deg,var(--bg),var(--bg2)) fixed;color:var(--fg);font:16px/1.6 system-ui,\"Segoe UI\",sans-serif}\n"
    "main{max-width:640px;margin:auto;background:var(--card);border:1px solid var(--line);border-radius:22px;padding:28px;box-shadow:0 18px 50px rgba(40,30,90,.14);overflow:hidden}\n"
    "h1{margin:26px 0 10px;font-size:1.2rem;line-height:1.3}\n"
    "h1:first-of-type{margin:-28px -28px 20px;padding:34px 28px;font-size:2rem;color:#fff;background:linear-gradient(120deg,var(--accent),var(--accent2))}\n"
    "p{margin:10px 0;overflow-wrap:anywhere}\n"
    "ul{list-style:none;margin:10px 0;padding:0}\n"
    "li{margin:6px 0;padding:10px 14px;background:var(--soft);border:1px solid var(--line);border-radius:10px;overflow-wrap:anywhere}\n"
    "label{display:block;margin:16px 0 8px;font-weight:600}\n"
    "input{display:block;width:100%;margin-top:6px;padding:12px 14px;font:inherit;font-weight:400;color:inherit;background:var(--soft);border:1px solid var(--line);border-radius:12px}\n"
    "button{margin:5px 8px 5px 0;padding:11px 20px;font:inherit;font-weight:600;color:#fff;background:var(--accent);border:0;border-radius:999px;cursor:pointer;box-shadow:0 4px 12px rgba(79,70,229,.28)}\n"
    "button:hover{filter:brightness(1.1)}\n"
    "button:focus-visible,input:focus-visible{outline:3px solid var(--accent);outline-offset:2px}\n"
    ".said,.problem{margin-top:18px;padding:12px 16px;border-radius:12px;background:var(--soft);border:1px solid var(--line);border-left:5px solid var(--accent)}\n"
    ".problem{border-left-color:#d0443c}\n";

/* Run the page lines and return the finished page. */
static const char *draw(void)
{
    Buffer parts = {0};
    Texts said = {0};
    put(&parts, "");
    site->parts = &parts;
    site->button_count = 0;
    site->inputs.count = 0;
    site->drawing++;
    const char *problem = site->problem;
    const char *volatile title = "Plain";
    saying = &said;
    depth = 0;

    Trap here;
    here.up = trap;
    trap = &here;
    if (TRY(here)) {
        problem = describe();
    } else {
        const char *words = show(evaluate(site->title, &site->scope));
        title = copy_text(words, strlen(words));
        Value given;
        execute(site->body, &site->scope, &given);
    }
    trap = here.up;
    saying = NULL;
    loops.count = 0;
    site->parts = NULL;
    for (int i = 0; i < site->said.count; i++)
        PUSH(said.items, said.count, said.room, site->said.items[i]);

    Buffer page = {0};
    put(&page, "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
               "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>");
    escaped(&page, title);
    put(&page, "</title><style>");
    put(&page, STYLE);
    put(&page, "</style></head><body><main><form method=\"post\" action=\"/\" autocomplete=\"off\">");
    put(&page, format("<input type=\"hidden\" name=\"token\" value=\"%s\">"
                      "<input type=\"hidden\" name=\"drawing\" value=\"%d\">",
                      site->token, site->drawing));
    put(&page, parts.text);
    for (int i = 0; i < said.count; i++) {
        put(&page, "<p class=\"said\">");
        escaped(&page, said.items[i]);
        put(&page, "</p>");
    }
    if (problem) {
        put(&page, "<p class=\"problem\">");
        escaped(&page, problem);
        put(&page, "</p>");
    }
    put(&page, "</form></main></body></html>");
    return page.text;
}

/* A sent form: names and values. The first value of a name wins. */
static const char *form_value(Map *form, const char *name)
{
    Value *found = look(form, name);
    return found ? found->p : NULL;
}

static int hex_digit(char c)
{
    if (digit((unsigned char)c))
        return c - '0';
    c |= 32;
    return c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1;
}

static const char *decoded(const char *text, size_t length)
{
    Buffer out = {0};
    put(&out, "");
    for (size_t i = 0; i < length; i++) {
        char c = text[i] == '+' ? ' ' : text[i];
        if (c == '%' && i + 2 < length && hex_digit(text[i + 1]) >= 0
            && hex_digit(text[i + 2]) >= 0) {
            c = (char)(hex_digit(text[i + 1]) * 16 + hex_digit(text[i + 2]));
            i += 2;
        }
        put_bytes(&out, &c, 1);
    }
    return to_utf8(to_wide(out.text));      /* bad bytes become the "unknown" sign */
}

/* Keep what was typed, then run the lines of the pressed button. */
static void press(Map *form)
{
    site->said.count = 0;
    site->problem = NULL;
    for (int i = 0; i < site->inputs.count; i++) {
        const char *typed = form_value(form, format("box_%s", site->inputs.items[i]));
        if (typed)
            store(site->scope.own, site->inputs.items[i], to_value(strip(typed)));
    }
    const char *drawing = form_value(form, "drawing"), *number = form_value(form, "button");
    if (!drawing || strcmp(drawing, format("%d", site->drawing)))
        return;                        /* the button belongs to an older copy of the page */
    if (!number || !*number || strspn(number, "0123456789") != strlen(number)
        || strtod(number, NULL) >= site->button_count)
        return;
    Press pressed = site->buttons[atoi(number)];
    for (int i = 0; i < pressed.loops.count; i++)
        store(site->scope.own, pressed.loops.names[i], pressed.loops.values[i]);
    saying = &site->said;
    depth = 0;
    Trap here;
    here.up = trap;
    trap = &here;
    if (TRY(here)) {
        site->problem = describe();
    } else {
        Value given;
        execute(pressed.body, &site->scope, &given);
    }
    trap = here.up;
    saying = NULL;
}

/* ------------------------------------------------------------------ server */

#define MOST_HEADERS 65536
#define MOST_FORM 100000
#define MOST_CALLERS 16

typedef struct { SOCKET socket; Buffer got; } Caller;

static void send_all(SOCKET to, const char *bytes, size_t length)
{
    while (length) {
        int sent = send(to, bytes, length > 65536 ? 65536 : (int)length, 0);
        if (sent <= 0)
            return;
        bytes += sent;
        length -= (size_t)sent;
    }
}

static void reply(SOCKET to, const char *status, const char *extra, const char *body)
{
    const char *head = format("HTTP/1.0 %s\r\nContent-Type: text/html; charset=utf-8\r\n"
                              "Content-Length: %zu\r\nConnection: close\r\n%s\r\n",
                              status, strlen(body), extra);
    send_all(to, head, strlen(head));
    send_all(to, body, strlen(body));
}

/* The value of a header, or NULL. */
static const char *header_of(const char *head, const char *name)
{
    size_t length = strlen(name);
    for (const char *p = strchr(head, '\n'); p; p = strchr(p, '\n')) {
        p++;
        if (!_strnicmp(p, name, length) && p[length] == ':')
            return trimmed(p + length + 1, strcspn(p + length + 1, "\r\n"));
    }
    return NULL;
}

/* Answer a request if all of it has arrived. 1 means: finished with this caller. */
static int answer_caller(Caller *caller)
{
    const char *head = caller->got.text, *end = strstr(head, "\r\n\r\n");
    if (!end) {
        if (caller->got.length <= MOST_HEADERS)
            return 0;
        reply(caller->socket, "431 Too Large", "", "Too large.");
        return 1;
    }
    const char *body = end + 4;
    const char *length_text = header_of(head, "Content-Length");
    long long length = length_text ? strtoll(length_text, NULL, 10) : 0;
    int posted = starts(head, "POST ");
    if (length < 0) {
        reply(caller->socket, "400 Bad Request", "", "Bad request.");
        return 1;
    }
    if (posted && length > MOST_FORM) {
        reply(caller->socket, "413 Too Large", "", "Too large.");
        return 1;
    }
    size_t arrived = caller->got.length - (size_t)(body - head);
    if (posted && arrived < (size_t)length)
        return 0;

    const char *host = header_of(head, "Host");
    const char *colon = host ? strrchr(host, ':') : NULL;
    if (colon)
        host = copy_text(host, (size_t)(colon - host));
    if (!host || (strcmp(host, "127.0.0.1") && strcmp(host, "localhost"))) {
        reply(caller->socket, "403 Forbidden", "", "Forbidden.");
    } else if (starts(head, "GET ")) {
        if (starts(head, "GET / "))
            reply(caller->socket, "200 OK", "Cache-Control: no-store\r\n", draw());
        else
            reply(caller->socket, "404 Not Found", "", "Not found.");
    } else if (posted) {
        Map form = {0};
        const char *p = body, *stop = body + length;
        while (p < stop) {
            const char *next = memchr(p, '&', (size_t)(stop - p));
            next = next ? next : stop;
            if (next > p) {
                const char *equals = memchr(p, '=', (size_t)(next - p));
                const char *name = decoded(p, (size_t)((equals ? equals : next) - p));
                const char *value = equals ? decoded(equals + 1, (size_t)(next - equals - 1)) : "";
                if (!look(&form, name))
                    store(&form, name, text_value(value));
            }
            p = next + 1;
        }
        const char *token = form_value(&form, "token");
        int wrong = !token || strlen(token) != 32;
        for (int i = 0; !wrong && i < 32; i++)
            wrong |= token[i] ^ site->token[i];
        if (wrong) {
            reply(caller->socket, "403 Forbidden", "", "Forbidden.");
        } else {
            press(&form);
            reply(caller->socket, "303 See Other", "Location: /\r\n", "");
        }
    } else {
        reply(caller->socket, "501 Not Implemented", "", "Not supported.");
    }
    return 1;
}

static SOCKET listen_on(int port)
{
    SOCKET made = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    struct sockaddr_in address = {0};
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    address.sin_port = htons((u_short)port);
    int alone = 1;
    setsockopt(made, SOL_SOCKET, SO_EXCLUSIVEADDRUSE, (char *)&alone, sizeof alone);
    if (bind(made, (struct sockaddr *)&address, sizeof address) || listen(made, 16)) {
        closesocket(made);
        return INVALID_SOCKET;
    }
    return made;
}

static BOOL WINAPI stopped(DWORD event)
{
    (void)event;
    fputs("\nStopped.\n", stdout);
    fflush(stdout);
    ExitProcess(1);
}

/* Show the page until Ctrl+C. */
static void serve(int open_browser)
{
    WSADATA started;
    if (WSAStartup(MAKEWORD(2, 2), &started))
        fail(0, "I cannot use the network on this computer.");
    SOCKET door = listen_on(8000);
    if (door == INVALID_SOCKET)
        door = listen_on(0);                 /* port busy: take any free one */
    struct sockaddr_in address;
    int size = sizeof address;
    if (door == INVALID_SOCKET || getsockname(door, (struct sockaddr *)&address, &size))
        fail(0, "I cannot start the page on this computer.");
    const char *link = format("http://127.0.0.1:%d/", ntohs(address.sin_port));
    say(format("Your page is ready: %s\nPress Ctrl+C to stop.", link));
    SetConsoleCtrlHandler(stopped, TRUE);
    if (open_browser)
        ShellExecuteW(NULL, L"open", to_wide(link), NULL, NULL, SW_SHOWNORMAL);

    /* Browsers open spare connections and leave them silent, so wait on all at once. */
    static Caller callers[MOST_CALLERS];
    int count = 0;
    for (;;) {
        fd_set ready;
        FD_ZERO(&ready);
        FD_SET(door, &ready);
        for (int i = 0; i < count; i++)
            FD_SET(callers[i].socket, &ready);
        if (select(0, &ready, NULL, NULL, NULL) == SOCKET_ERROR)
            fail(0, "The page stopped working.");
        for (int i = 0; i < count; i++) {
            Caller *caller = &callers[i];
            if (!FD_ISSET(caller->socket, &ready))
                continue;
            char part[4096];
            int got = recv(caller->socket, part, sizeof part, 0);
            if (got > 0)
                put_bytes(&caller->got, part, (size_t)got);
            if (got <= 0 || answer_caller(caller)) {
                shutdown(caller->socket, SD_SEND);
                closesocket(caller->socket);
                free(caller->got.text);
                callers[i--] = callers[--count];
            }
        }
        if (FD_ISSET(door, &ready)) {
            SOCKET new_caller = accept(door, NULL, NULL);
            if (new_caller == INVALID_SOCKET)
                continue;
            if (count == MOST_CALLERS) {     /* drop the one waiting longest */
                closesocket(callers[0].socket);
                free(callers[0].got.text);
                memmove(callers, callers + 1, (size_t)--count * sizeof(Caller));
            }
            DWORD patience = 5000;
            setsockopt(new_caller, SOL_SOCKET, SO_SNDTIMEO, (char *)&patience, sizeof patience);
            callers[count] = (Caller){new_caller, {0}};
            put(&callers[count].got, "");
            count++;
        }
    }
}

/* ---------------------------------------------------------------- reading */

static int web_word(const char *word)
{
    static const char *WEB[] = {"page", "heading", "text", "bullets", "input", "button", NULL};
    return one_of(word, WEB);
}

/* Is this word a sentence of a package the program uses? */
static int package_sentence(Program *program, const char *word)
{
    return (program->uses_files && !strcmp(word, "save"))
           || (program->uses_time && !strcmp(word, "wait"))
           || (program->uses_web && web_word(word));
}

/* A sentence from files, time or web. NULL: the line is something else. */
static Statement *package_line(Program *program, int number, int indent, const char *word,
                               const char *rest)
{
    int is_save = !strcmp(word, "save"), is_wait = !strcmp(word, "wait");
    if (!is_save && !is_wait && !web_word(word))
        return NULL;
    if (!package_sentence(program, word)) {
        if (own_action(program, word))
            return NULL;
        fail(number, "To use '%s', add this line at the top: use %s", word,
             is_save ? "files" : is_wait ? "time" : "web");
    }
    if (is_save) {
        Parser *parser = parser_for(program, rest, number);
        Statement *made = new_statement(program, S_SAVE, number);
        made->a = either(parser);
        if (!take(parser, "to"))
            fail(number, "Write it like this: save shopping to \"list.txt\"");
        made->b = either(parser);
        finish(parser);
        return made;
    }
    if (is_wait) {
        size_t length = strlen(rest);
        length -= length && rest[length - 1] == 's';
        if (length < 8 || strncmp(rest + length - 6, "second", 6)
            || !blank((unsigned char)rest[length - 7]))
            fail(number, "Write it like this: wait 2 seconds");
        Statement *made = new_statement(program, S_WAIT, number);
        made->a = expression(program, trimmed(rest, length - 6), number);
        return made;
    }
    if (!strcmp(word, "input")) {
        const char *head, *name = called(rest, &head);
        if (!name || !*head)
            fail(number, "Write it like this: input \"Your name\" and call it name");
        Statement *made = new_statement(program, S_INPUT, number);
        made->a = expression(program, head, number);
        made->name = check_name(name, number);
        return made;
    }
    int type = !strcmp(word, "page") ? S_PAGE : !strcmp(word, "bullets") ? S_BULLETS
               : !strcmp(word, "button") ? S_BUTTON : S_SHOW;
    Statement *made = new_statement(program, type, number);
    made->name = word;
    made->a = expression(program, rest, number);
    if (type == S_PAGE)
        made->body = inner_block(program, number, indent);
    if (type == S_BUTTON) {
        Line *next = program->index < program->line_count ? &program->lines[program->index] : NULL;
        if (!next || next->indent <= indent || strcmp(next->text, "when clicked"))
            fail(number, "Under a button, write 'when clicked', pushed in by 4 spaces.");
        program->index++;
        made->body = inner_block(program, next->number, next->indent);
    }
    return made;
}
