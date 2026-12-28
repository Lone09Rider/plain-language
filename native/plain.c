/* Plain: a small programming language written in simple English.
 *
 * This is the whole language tool in one C file. The finished plain.exe needs
 * nothing else installed: no Python, no libraries, only Windows.
 *
 *   plain hello.plain         run a program
 *   plain build hello.plain   make hello.exe, which runs on its own
 *
 * It follows plain.py rule for rule, so the two say the same things.
 */
#define _CRT_RAND_S
#include <winsock2.h>
#include <windows.h>
#include <shellapi.h>
#include <fcntl.h>
#include <io.h>
#include <math.h>
#include <setjmp.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define VERSION "0.1"
#define LIMIT 1e15      /* whole numbers stay exact below this */
#define DEEPEST 1000    /* actions running inside each other */

/* ------------------------------------------------------------------ memory */

static void *new_bytes(size_t size)
{
    void *found = calloc(1, size ? size : 1);
    if (!found) {
        fputs("Problem: There is no memory left.\n", stdout);
        exit(1);
    }
    return found;
}

static void *resize(void *old, size_t size)
{
    void *found = realloc(old, size ? size : 1);
    if (!found) {
        fputs("Problem: There is no memory left.\n", stdout);
        exit(1);
    }
    return found;
}

#define NEW(type) ((type *)new_bytes(sizeof(type)))
/* Add one item to a growing array. */
#define PUSH(array, count, room, item) do {                                  \
        if ((count) == (room)) {                                             \
            (room) = (room) * 2 + 4;                                         \
            (array) = resize((array), (size_t)(room) * sizeof(*(array)));    \
        }                                                                    \
        (array)[(count)++] = (item);                                         \
    } while (0)

static char *copy_text(const char *text, size_t length)
{
    char *made = new_bytes(length + 1);
    memcpy(made, text, length);
    return made;
}

typedef struct { char *text; size_t length, room; } Buffer;

static void put_bytes(Buffer *buffer, const char *text, size_t length)
{
    if (buffer->length + length + 1 > buffer->room) {
        buffer->room = (buffer->length + length + 1) * 2;
        buffer->text = resize(buffer->text, buffer->room);
    }
    memcpy(buffer->text + buffer->length, text, length);
    buffer->length += length;
    buffer->text[buffer->length] = 0;
}

static void put(Buffer *buffer, const char *text) { put_bytes(buffer, text, strlen(text)); }

static char *text_of(Buffer *buffer) { return buffer->text ? buffer->text : copy_text("", 0); }

static char *format(const char *pattern, ...)
{
    va_list values;
    va_start(values, pattern);
    int length = vsnprintf(NULL, 0, pattern, values);
    va_end(values);
    char *made = new_bytes((size_t)length + 1);
    va_start(values, pattern);
    vsnprintf(made, (size_t)length + 1, pattern, values);
    va_end(values);
    return made;
}

/* ------------------------------------------------------------------ errors */

typedef struct Trap { jmp_buf jump; struct Trap *up; } Trap;

/* Jump straight back, without Windows unwinding the stack: that crashes here. */
#define TRY(t) _setjmp((t).jump, NULL)

static Trap *trap;
static const char *error_message;
static int error_line;
static int depth;

static _Noreturn void raise_again(const char *message, int line)
{
    error_message = message;
    error_line = line;
    longjmp(trap->jump, 1);
}

#define fail(line, ...) raise_again(format(__VA_ARGS__), (line))

/* ------------------------------------------------------------------ values */

enum { NOTHING, WHOLE, FRACTION, ANSWER, TEXT, BIG, LIST, TABLE, THING };

typedef struct Value {
    int kind;
    double n;          /* numbers and yes/no */
    void *p;           /* text, list, table or thing */
} Value;

typedef struct { Value *items, *keys; int count, room; } Group;   /* list or table */

typedef struct Kind Kind;
typedef struct { Kind *kind; const char **names; Value *values; int count; } Thing;

static Value number_value(double n, int kind) { Value v = {kind, n, NULL}; return v; }
static Value answer(int yes) { return number_value(yes ? 1 : 0, ANSWER); }
static Value text_value(const char *text) { Value v = {TEXT, 0, (void *)text}; return v; }

static int is_numeric(Value v) { return v.kind == WHOLE || v.kind == FRACTION || v.kind == ANSWER; }
static int is_texty(Value v) { return v.kind == TEXT || v.kind == BIG; }

static Value group_value(int kind, Group *group) { Value v = {kind, 0, group}; return v; }

static void append(Group *group, Value item, Value key)
{
    if (group->count == group->room) {
        group->room = group->room * 2 + 4;
        group->items = resize(group->items, (size_t)group->room * sizeof(Value));
        group->keys = resize(group->keys, (size_t)group->room * sizeof(Value));
    }
    group->items[group->count] = item;
    group->keys[group->count] = key;
    group->count++;
}

/* Remembering a list makes a new list, not a second name for the old one. */
static Value copied(Value v)
{
    if (v.kind != LIST)
        return v;
    Group *old = v.p, *made = NEW(Group);
    for (int i = 0; i < old->count; i++)
        append(made, old->items[i], old->keys[i]);
    return group_value(LIST, made);
}

/* How a decimal number is written: the fewest digits that give it back. */
static void write_decimal(char *out, double n)
{
    for (int digits = 1; digits <= 17; digits++) {
        sprintf(out, "%.*g", digits, n);
        if (strtod(out, NULL) == n)
            break;
    }
    if (strchr(out, 'e') && fabs(n) >= 1e-4 && fabs(n) < 1e16)
        sprintf(out, "%.0f", n);
}

static const char *article(const char *word)
{
    return format("%s %s", word[0] && strchr("aeiouAEIOU", word[0]) ? "an" : "a", word);
}

static const char *kind_name(Kind *kind);

static void write_value(Buffer *out, Value v, int level)
{
    char number[64];
    switch (v.kind) {
    case NOTHING:
        put(out, "None");
        break;
    case ANSWER:
        put(out, v.n ? "yes" : "no");
        break;
    case WHOLE:
    case FRACTION:
        if (v.n == 0)
            put(out, "0");
        else if (v.n == floor(v.n)) {
            sprintf(number, "%.0f", v.n);
            put(out, number);
        } else {
            write_decimal(number, v.n);
            put(out, number);
        }
        break;
    case TEXT:
    case BIG:
        put(out, v.p);
        break;
    case LIST:
    case TABLE: {
        Group *group = v.p;
        if (!group->count)
            put(out, "nothing");
        else if (level > 20)
            put(out, "...");
        else
            for (int i = 0; i < group->count; i++) {
                if (i)
                    put(out, ", ");
                if (v.kind == TABLE) {
                    write_value(out, group->keys[i], level + 1);
                    put(out, ": ");
                }
                write_value(out, group->items[i], level + 1);
            }
        break;
    }
    case THING: {
        Thing *thing = v.p;
        put(out, article(kind_name(thing->kind)));
        if (thing->count) {
            put(out, " (");
            for (int i = 0; i < thing->count; i++) {
                if (i)
                    put(out, ", ");
                put(out, thing->names[i]);
                put(out, ": ");
                Value inside = thing->values[i];
                /* A thing inside a thing is only named, so two friends cannot loop for ever. */
                if (inside.kind == THING)
                    put(out, article(kind_name(((Thing *)inside.p)->kind)));
                else if (level > 20)
                    put(out, "...");
                else
                    write_value(out, inside, level + 1);
            }
            put(out, ")");
        }
        break;
    }
    }
}

static const char *show(Value v)
{
    if (is_texty(v))
        return v.p;
    Buffer out = {0};
    write_value(&out, v, 0);
    return text_of(&out);
}

static int truth(Value v)
{
    if (is_numeric(v))
        return v.n != 0;
    if (is_texty(v))
        return ((char *)v.p)[0] != 0;
    if (v.kind == LIST || v.kind == TABLE)
        return ((Group *)v.p)->count != 0;
    return v.kind != NOTHING;
}

static int find_key(Group *table, Value key);

static int equal(Value a, Value b, int level)
{
    if (is_numeric(a) && is_numeric(b))
        return a.n == b.n;
    if (is_texty(a) && is_texty(b))
        return strcmp(a.p, b.p) == 0;
    if (a.kind != b.kind)
        return 0;
    if (a.p == b.p)
        return 1;
    if (level > 20 || (a.kind != LIST && a.kind != TABLE))
        return 0;
    Group *x = a.p, *y = b.p;
    if (x->count != y->count)
        return 0;
    for (int i = 0; i < x->count; i++) {
        int j = a.kind == LIST ? i : find_key(y, x->keys[i]);
        if (j < 0 || !equal(x->items[i], y->items[j], level + 1))
            return 0;
    }
    return 1;
}

static int find_key(Group *table, Value key)
{
    for (int i = 0; i < table->count; i++)
        if (equal(table->keys[i], key, 0))
            return i;
    return -1;
}

/* A number that is too long to do maths with stays as it was typed. */
static Value to_value(const char *text)
{
    const char *p = text + (*text == '-');
    size_t whole = strspn(p, "0123456789");
    if (whole && (p[0] != '0' || whole == 1)) {
        if (!p[whole] && strcmp(text, "-0") != 0) {
            Value v = {BIG, 0, (void *)text};
            return whole <= 15 ? number_value(strtod(text, NULL), WHOLE) : v;
        }
    }
    if (whole && (p[whole] == '.' || p[whole] == 'e')) {
        char *end, written[80];
        double n = strtod(text, &end);
        if (!*end && fabs(n) < LIMIT) {
            if (n == floor(n) && fabs(n) < 1e16)
                sprintf(written, "%.1f", n);
            else
                write_decimal(written, n);
            if (!strcmp(written, text))
                return number_value(n, FRACTION);
        }
    }
    return text_value(text);
}

/* ------------------------------------------------------------------- names */

typedef struct { const char **names; Value *values; int count, room; } Map;

static Value *look(Map *map, const char *name)
{
    if (map)
        for (int i = 0; i < map->count; i++)
            if (!strcmp(map->names[i], name))
                return &map->values[i];
    return NULL;
}

static void store(Map *map, const char *name, Value value)
{
    Value *found = look(map, name);
    if (found) {
        *found = value;
        return;
    }
    if (map->count == map->room) {
        map->room = map->room * 2 + 4;
        map->names = resize(map->names, (size_t)map->room * sizeof(char *));
        map->values = resize(map->values, (size_t)map->room * sizeof(Value));
    }
    map->names[map->count] = name;
    map->values[map->count] = value;
    map->count++;
}

/* Own values first, then the ones outside every action. */
typedef struct { Map *own, *outer; Kind *kind; } Scope;

static Value *find(Scope *scope, const char *name)
{
    Value *found = look(scope->own, name);
    return found ? found : look(scope->outer, name);
}

/* ------------------------------------------------------------------- shape */

typedef struct Node Node;
typedef struct Statement Statement;
typedef struct Program Program;

typedef struct { Statement **items; int count, room; void *code; } Block;
typedef struct { Node **items; int count, room; } Nodes;

enum { E_VALUE, E_READ, E_ME, E_FIELD, E_OR, E_AND, E_NOT, E_IS_A, E_BETWEEN,
       E_EQUAL, E_NOT_EQUAL, E_MORE, E_LESS, E_AT_LEAST, E_AT_MOST,
       E_ADD, E_TAKE, E_TIMES, E_DIVIDE, E_REMAINDER,
       E_EMPTY_LIST, E_LIST, E_ITEM, E_LENGTH, E_EMPTY_TABLE, E_VALUE_FOR, E_KEYS, E_HAS,
       E_TOTAL, E_AVERAGE, E_SMALLEST, E_LARGEST, E_RANDOM, E_ROUNDED,
       E_CAPITALS, E_SMALL, E_SPLIT, E_JOINED,
       E_CONTENTS, E_LINES, E_EXISTS, E_CURRENT_TIME, E_TODAY };

struct Node {
    int op, line;
    Node *a, *b, *c;
    Nodes items;
    Value value;
    const char *name;
};

enum { S_SAY, S_ASK, S_REMEMBER, S_CHANGE, S_IF, S_REPEAT, S_GIVE, S_CALL, S_WHILE, S_COUNT,
       S_STOP, S_SKIP, S_CHOOSE, S_TRY, S_FAIL, S_MAKE, S_TELL, S_SET,
       S_ADD, S_REMOVE, S_SORT, S_PUT, S_EACH,
       S_SAVE, S_WAIT, S_PAGE, S_SHOW, S_BULLETS, S_INPUT, S_BUTTON };

typedef struct { Nodes choices; Block body; } Way;

struct Statement {
    int type, line;
    Node *a, *b, *c;
    Nodes values;
    Block body, other;
    const char *name, *result;
    Way *ways;
    int way_count, way_room;
    Program *home;          /* the program the line was written in */
};

typedef struct {
    const char *name;
    const char **parameters;
    int count;
    Block body;
    Program *home;
} Action;

typedef struct { const char *name; Node *start; } Part;

struct Kind {
    const char *name, *parent_name;
    Kind *parent;
    Program *home;
    int line;
    Part *has;
    int has_count, has_room;
    Action **actions;
    int action_count, action_room;
};

static const char *kind_name(Kind *kind) { return kind->name; }

typedef struct { int number, indent; char *text; } Line;
typedef struct { const char *name; int count, line; } Use;

struct Program {
    const char *folder;     /* where the program's files are */
    const char *name;       /* set when this is a package */
    const char *found;      /* where to look for the packages it uses */
    const char *source;
    Line *lines;
    int line_count, line_room, index;
    int uses_list, uses_math, uses_text, uses_files, uses_time, uses_web;
    int teaching, loop_depth;
    Kind *method_of;
    Map globals;
    Block body;
    Action **actions;
    int action_count, action_room;
    Kind **kinds;
    int kind_count, kind_room;
    Use *calls, *makes;
    int call_count, call_room, make_count, make_room;
};

/* ------------------------------------------------------------------- words */

enum { T_END, T_TEXT, T_NUMBER, T_WORD, T_SYMBOL };

typedef struct { int type; const char *text; double n; int kind; } Token;

typedef struct {
    Token *tokens;
    int count, room, at, line;
    Program *program;
} Parser;

static int letter(unsigned char c) { return c == '_' || (unsigned)((c | 32) - 'a') < 26u; }
static int digit(unsigned char c) { return (unsigned)(c - '0') < 10u; }
static int word_more(unsigned char c) { return letter(c) || digit(c) || c >= 0x80; }
static int blank(unsigned char c) { return c == ' ' || (c >= 9 && c <= 13); }

/* How many bytes the character that starts here takes. */
static int width(const char *p)
{
    int length = 1;
    while (((unsigned char)p[length] & 0xC0) == 0x80)
        length++;
    return length;
}

static int is_name(const char *text)
{
    if (!letter((unsigned char)*text))
        return 0;
    while (*++text)
        if (!word_more((unsigned char)*text))
            return 0;
    return 1;
}

static const char *WORDS[] = {"and", "or", "not", "is", "plus", "minus", "times", "divided", "by",
                              "yes", "no", "remainder", "between", NULL};
static const char *RESERVED[] = {"say", "ask", "remember", "change", "if", "otherwise", "repeat",
                                 "how", "use", "note", "give", "my", "me", NULL};

static int one_of(const char *word, const char **list)
{
    for (; *list; list++)
        if (!strcmp(word, *list))
            return 1;
    return 0;
}

static Parser *parser_for(Program *program, const char *text, int line)
{
    Parser *parser = NEW(Parser);
    parser->line = line;
    parser->program = program;
    const char *p = text;
    for (;;) {
        while (blank((unsigned char)*p))
            p++;
        if (!*p)
            break;
        Token token = {0};
        const char *start = p;
        if (*p == '"' && strchr(p + 1, '"')) {
            const char *end = strchr(p + 1, '"');
            token.type = T_TEXT;
            token.text = copy_text(p + 1, (size_t)(end - p - 1));
            p = end + 1;
        } else if (digit((unsigned char)*p)) {
            token.type = T_NUMBER;
            token.kind = WHOLE;
            while (digit((unsigned char)*p))
                p++;
            if (*p == '.' && digit((unsigned char)p[1])) {
                token.kind = FRACTION;
                for (p++; digit((unsigned char)*p); p++)
                    ;
            }
            token.text = copy_text(start, (size_t)(p - start));
            token.n = strtod(token.text, NULL);
        } else if (letter((unsigned char)*p)) {
            while (word_more((unsigned char)*p))
                p++;
            token.type = T_WORD;
            token.text = copy_text(start, (size_t)(p - start));
        } else if (p[0] == '\'' && p[1] == 's' && !word_more((unsigned char)p[2])) {
            token.type = T_SYMBOL;
            token.text = "'s";
            p += 2;
        } else if (strchr("-+*/(),", *p)) {
            token.type = T_SYMBOL;
            token.text = copy_text(p, 1);
            p++;
        } else if (*p == '"') {
            fail(line, "A text is missing its closing quote (\").");
        } else {
            fail(line, "I don't understand the symbol %s", copy_text(p, (size_t)width(p)));
        }
        PUSH(parser->tokens, parser->count, parser->room, token);
    }
    if (!parser->count)
        fail(line, "Something is missing at the end of this line.");
    return parser;
}

static Token *peek(Parser *parser, int offset)
{
    static Token end = {T_END, "", 0, 0};
    int i = parser->at + offset;
    return i < parser->count ? &parser->tokens[i] : &end;
}

static int is_word(Token *token, const char *word)
{
    return (token->type == T_WORD || token->type == T_SYMBOL) && !strcmp(token->text, word);
}

/* Take the given words (separated by spaces) if they come next. */
static int take(Parser *parser, const char *words)
{
    int offset = 0;
    for (const char *p = words; *p; offset++) {
        size_t length = strcspn(p, " ");
        Token *token = peek(parser, offset);
        if ((token->type != T_WORD && token->type != T_SYMBOL) || strlen(token->text) != length
            || memcmp(token->text, p, length))
            return 0;
        p += length + (p[length] == ' ');
    }
    parser->at += offset;
    return 1;
}

/* Words that come from a package: say which one is missing. */
static int package_words(Parser *parser, const char *words, int used, const char *package)
{
    if (!take(parser, words))
        return 0;
    if (!used)
        fail(parser->line, "To use '%s', add this line at the top: use %s", words, package);
    return 1;
}

static int phrase(Parser *parser, const char *words)
{
    return package_words(parser, words, parser->program->uses_list, "list");
}

static int math_words(Parser *parser, const char *words)
{
    return package_words(parser, words, parser->program->uses_math, "math");
}

static int text_words(Parser *parser, const char *words)
{
    return package_words(parser, words, parser->program->uses_text, "text");
}

static void finish(Parser *parser)
{
    if (parser->at < parser->count)
        fail(parser->line, "I did not expect '%s' here.", peek(parser, 0)->text);
}

static Node *node(int op, int line)
{
    Node *made = NEW(Node);
    made->op = op;
    made->line = line;
    return made;
}

static Node *pair(int op, int line, Node *a, Node *b)
{
    Node *made = node(op, line);
    made->a = a;
    made->b = b;
    return made;
}

static Node *constant(Value value, int line)
{
    Node *made = node(E_VALUE, line);
    made->value = value;
    return made;
}

static Node *either(Parser *parser);
static Node *sum(Parser *parser);
static Node *single(Parser *parser);

static const char *field_name(Parser *parser)
{
    Token *token = peek(parser, 0);
    if (token->type != T_WORD)
        fail(parser->line, "Say which part you mean, like: pet's name");
    parser->at++;
    return token->text;
}

static Node *field(Parser *parser, Node *source, const char *name)
{
    Node *made = pair(E_FIELD, parser->line, source, NULL);
    made->name = name;
    return made;
}

static Node *atom(Parser *parser)
{
    int line = parser->line;
    if (take(parser, "my"))
        return field(parser, node(E_ME, line), field_name(parser));
    if (take(parser, "me"))
        return node(E_ME, line);
    static const struct { const char *words; int op; } OF_NUMBERS[] = {
        {"total of", E_TOTAL}, {"average of", E_AVERAGE},
        {"smallest of", E_SMALLEST}, {"largest of", E_LARGEST}};
    for (int i = 0; i < 4; i++)
        if (math_words(parser, OF_NUMBERS[i].words))
            return pair(OF_NUMBERS[i].op, line, single(parser), NULL);
    if (math_words(parser, "random number from")) {
        Node *low = sum(parser);
        if (!take(parser, "to"))
            fail(line, "Write it like this: random number from 1 to 10");
        return pair(E_RANDOM, line, low, sum(parser));
    }
    if (package_words(parser, "length of",
                      parser->program->uses_text || parser->program->uses_list, "text"))
        return pair(E_LENGTH, line, single(parser), NULL);
    static const struct { const char *words; int op; } FROM_FILES[] = {
        {"contents of", E_CONTENTS}, {"lines of", E_LINES}};
    for (int i = 0; i < 2; i++)
        if (package_words(parser, FROM_FILES[i].words, parser->program->uses_files, "files")) {
            Node *made = pair(FROM_FILES[i].op, line, single(parser), NULL);
            made->name = parser->program->folder;
            return made;
        }
    if (package_words(parser, "current time", parser->program->uses_time, "time"))
        return node(E_CURRENT_TIME, line);
    if (phrase(parser, "empty list"))
        return node(E_EMPTY_LIST, line);
    if (phrase(parser, "list of")) {
        Node *made = node(E_LIST, line);
        do
            PUSH(made->items.items, made->items.count, made->items.room, either(parser));
        while (take(parser, ","));
        return made;
    }
    if (phrase(parser, "item number")) {
        Node *position = sum(parser);
        if (!take(parser, "of"))
            fail(line, "Write it like this: item number 1 of shopping");
        return pair(E_ITEM, line, position, single(parser));
    }
    if (phrase(parser, "empty table"))
        return node(E_EMPTY_TABLE, line);
    if (phrase(parser, "value for")) {
        Node *key = sum(parser);
        if (!take(parser, "in"))
            fail(line, "Write it like this: value for \"apple\" in prices");
        return pair(E_VALUE_FOR, line, key, single(parser));
    }
    if (phrase(parser, "keys of"))
        return pair(E_KEYS, line, single(parser), NULL);

    Token *token = peek(parser, 0);
    parser->at++;
    if (token->type == T_TEXT)
        return constant(text_value(token->text), line);
    if (token->type == T_NUMBER) {
        if (token->n >= LIMIT)
            fail(line, "This number is too big.");
        return constant(number_value(token->n, token->kind), line);
    }
    if (is_word(token, "-"))
        return pair(E_TAKE, line, constant(number_value(0, WHOLE), line), single(parser));
    if (is_word(token, "(")) {
        Node *inner = either(parser);
        if (!take(parser, ")"))
            fail(line, "A closing bracket ) is missing.");
        return inner;
    }
    if (token->type == T_WORD && (!strcmp(token->text, "yes") || !strcmp(token->text, "no")))
        return constant(answer(token->text[0] == 'y'), line);
    if (token->type == T_WORD && !one_of(token->text, WORDS)) {
        Node *made = node(E_READ, line);
        made->name = token->text;
        if (parser->program->uses_time && !strcmp(token->text, "today"))
            made->op = E_TODAY;
        return made;
    }
    fail(line, "A value is missing or in the wrong place.");
}

static Node *single(Parser *parser)
{
    Node *result = atom(parser);
    while (take(parser, "'s"))
        result = field(parser, result, field_name(parser));
    return result;
}

/* One value with any words that follow it, like: name in capitals */
static Node *followed(Parser *parser)
{
    Node *result = single(parser);
    for (;;) {
        int line = parser->line;
        if (math_words(parser, "rounded"))
            result = pair(E_ROUNDED, line, result, NULL);
        else if (text_words(parser, "in capitals"))
            result = pair(E_CAPITALS, line, result, NULL);
        else if (text_words(parser, "in small letters"))
            result = pair(E_SMALL, line, result, NULL);
        else if (text_words(parser, "split by"))
            result = pair(E_SPLIT, line, result, single(parser));
        else if (text_words(parser, "joined with"))
            result = pair(E_JOINED, line, result, single(parser));
        else
            return result;
    }
}

static Node *product(Parser *parser)
{
    Node *left = followed(parser);
    for (;;) {
        int op;
        if (take(parser, "*") || take(parser, "times"))
            op = E_TIMES;
        else if (take(parser, "/") || take(parser, "divided by"))
            op = E_DIVIDE;
        else if (take(parser, "remainder"))
            op = E_REMAINDER;
        else
            return left;
        left = pair(op, parser->line, left, followed(parser));
    }
}

static Node *sum(Parser *parser)
{
    Node *left = product(parser);
    for (;;) {
        int op;
        if (take(parser, "+") || take(parser, "plus"))
            op = E_ADD;
        else if (take(parser, "-") || take(parser, "minus"))
            op = E_TAKE;
        else
            return left;
        left = pair(op, parser->line, left, product(parser));
    }
}

static Node *between(Parser *parser, Node *left, int negated)
{
    Node *made = pair(E_BETWEEN, parser->line, left, sum(parser));
    if (!take(parser, "and"))
        fail(parser->line, "Write it like this: age is between 13 and 19");
    made->c = sum(parser);
    return negated ? pair(E_NOT, parser->line, made, NULL) : made;
}

static Node *comparison(Parser *parser)
{
    static const struct { const char *words; int op; } COMPARISONS[] = {
        {"is not", E_NOT_EQUAL}, {"is more than", E_MORE}, {"is less than", E_LESS},
        {"is at least", E_AT_LEAST}, {"is at most", E_AT_MOST}, {"is", E_EQUAL}};
    Node *left = sum(parser);

    if (is_word(peek(parser, 0), "is")) {   /* is a number, is a list, is a Dog */
        int negated = is_word(peek(parser, 1), "not"), skip = negated ? 2 : 1;
        Token *article_word = peek(parser, skip), *name = peek(parser, skip + 1);
        if ((!strcmp(article_word->text, "a") || !strcmp(article_word->text, "an"))
            && name->type == T_WORD && !one_of(name->text, WORDS)) {
            parser->at += skip + 2;
            Node *made = pair(E_IS_A, parser->line, left, NULL);
            made->name = name->text;
            return negated ? pair(E_NOT, parser->line, made, NULL) : made;
        }
    }
    if (take(parser, "is between"))
        return between(parser, left, 0);
    if (take(parser, "is not between"))
        return between(parser, left, 1);
    for (int i = 0; i < 6; i++)
        if (take(parser, COMPARISONS[i].words))
            return pair(COMPARISONS[i].op, parser->line, left, sum(parser));
    if (phrase(parser, "has"))
        return pair(E_HAS, parser->line, left, sum(parser));
    if (package_words(parser, "exists", parser->program->uses_files, "files")) {
        Node *made = pair(E_EXISTS, parser->line, left, NULL);
        made->name = parser->program->folder;
        return made;
    }
    return left;
}

static Node *negation(Parser *parser)
{
    if (take(parser, "not"))
        return pair(E_NOT, parser->line, negation(parser), NULL);
    return comparison(parser);
}

static Node *both(Parser *parser)
{
    Node *left = negation(parser);
    while (take(parser, "and"))
        left = pair(E_AND, parser->line, left, negation(parser));
    return left;
}

static Node *either(Parser *parser)
{
    Node *left = both(parser);
    while (take(parser, "or"))
        left = pair(E_OR, parser->line, left, both(parser));
    return left;
}

/* One whole value: nothing may be left over. */
static Node *expression(Program *program, const char *text, int line)
{
    Parser *parser = parser_for(program, text, line);
    Node *result = either(parser);
    finish(parser);
    return result;
}

/* Values separated by commas, from where the parser stands. */
static Nodes several(Parser *parser)
{
    Nodes found = {0};
    do
        PUSH(found.items, found.count, found.room, either(parser));
    while (take(parser, ","));
    finish(parser);
    return found;
}

/* ------------------------------------------------------------------- lines */

static int starts(const char *text, const char *beginning)
{
    return !strncmp(text, beginning, strlen(beginning));
}

static const char *trimmed(const char *text, size_t length)
{
    while (length && blank((unsigned char)*text))
        text++, length--;
    while (length && blank((unsigned char)text[length - 1]))
        length--;
    return copy_text(text, length);
}

static const char *strip(const char *text) { return trimmed(text, strlen(text)); }

/* The name at the start of a text, or NULL. *after is moved past it. */
static const char *leading_name(const char *text, const char **after)
{
    if (!letter((unsigned char)*text))
        return NULL;
    const char *p = text;
    while (word_more((unsigned char)*p))
        p++;
    *after = p;
    return copy_text(text, (size_t)(p - text));
}

static const char *skip_blanks(const char *p)
{
    while (blank((unsigned char)*p))
        p++;
    return p;
}

/* Does it end with  and call it NAME ?  Then split it there. */
static const char *called(const char *rest, const char **head)
{
    static const char MARK[] = "and call it";
    size_t length = strlen(MARK);
    const char *end = rest + strlen(rest), *name = end;
    while (name > rest && word_more((unsigned char)name[-1]))
        name--;
    if (name == end || !letter((unsigned char)*name))
        return NULL;
    const char *p = name;
    while (p > rest && blank((unsigned char)p[-1]))
        p--;
    if (p == name || (size_t)(p - rest) < length || memcmp(p - length, MARK, length))
        return NULL;
    p -= length;
    if (p > rest && !blank((unsigned char)p[-1]))
        return NULL;
    *head = trimmed(rest, (size_t)(p - rest));
    return copy_text(name, (size_t)(end - name));
}

/* NAME, the joining word, then something:  score as 10 */
static const char *named_value(const char *rest, const char *joiner, const char **value)
{
    const char *p, *name = leading_name(rest, &p);
    if (!name || !blank((unsigned char)*p))
        return NULL;
    p = skip_blanks(p);
    if (!starts(p, joiner) || !blank((unsigned char)p[strlen(joiner)]))
        return NULL;
    *value = skip_blanks(p + strlen(joiner));
    return **value ? name : NULL;
}

static const char *check_name(const char *name, int line)
{
    if (one_of(name, WORDS) || one_of(name, RESERVED))
        fail(line, "'%s' is a word Plain already uses. Pick another name.", name);
    return name;
}

static void read_lines(Program *program, const char *source)
{
    int number = 0;
    for (const char *p = source; *p;) {
        size_t length = strcspn(p, "\r\n");
        number++;
        Buffer raw = {0};
        put(&raw, "");
        for (size_t i = 0, column = 0; i < length; i++) {
            if (p[i] == '\t') {
                do
                    put(&raw, " "), column++;
                while (column % 4);
            } else {
                put_bytes(&raw, p + i, 1);
                column += ((unsigned char)p[i] & 0xC0) != 0x80;
            }
        }
        const char *text = strip(raw.text);
        if (*text && strcmp(text, "note") && !starts(text, "note ") && !starts(text, "note:")) {
            Line line = {number, (int)(skip_blanks(raw.text) - raw.text), (char *)text};
            PUSH(program->lines, program->line_count, program->line_room, line);
        }
        p += length;
        p += *p == '\r' && p[1] == '\n' ? 2 : *p ? 1 : 0;
    }
}

/* -------------------------------------------------------------- statements */

static Action *find_action(Program *program, const char *name)
{
    for (int i = 0; i < program->action_count; i++)
        if (!strcmp(program->actions[i]->name, name))
            return program->actions[i];
    return NULL;
}

static Kind *find_kind(Program *program, const char *name)
{
    for (int i = 0; i < program->kind_count; i++)
        if (!strcmp(program->kinds[i]->name, name))
            return program->kinds[i];
    return NULL;
}

/* A program's own action may use any of the newer words as its name. */
static int own_action(Program *program, const char *word)
{
    size_t length = strlen(word);
    for (int i = 0; i < program->line_count; i++) {
        const char *p = program->lines[i].text;
        if (!starts(p, "how") || !blank((unsigned char)p[3]))
            continue;
        p = skip_blanks(p + 3);
        if (!starts(p, "to") || !blank((unsigned char)p[2]))
            continue;
        p = skip_blanks(p + 2);
        if (!strncmp(p, word, length) && (!p[length] || blank((unsigned char)p[length])))
            return 1;
    }
    return 0;
}

static Block block(Program *program, int indent);
static Statement *statement(Program *program, int number, int indent, const char *text);
static int package_sentence(Program *program, const char *word);
static Statement *package_line(Program *program, int number, int indent, const char *word,
                               const char *rest);
static Program *load(Program *program, const char *name, int number);

static Block inner_block(Program *program, int number, int indent)
{
    if (program->index >= program->line_count || program->lines[program->index].indent <= indent)
        fail(number, "The lines that belong under this one are missing. "
                     "Push them in with 4 spaces.");
    return block(program, program->lines[program->index].indent);
}

static Block loop_block(Program *program, int number, int indent)
{
    program->loop_depth++;
    Block body = inner_block(program, number, indent);
    program->loop_depth--;
    return body;
}

static Statement *new_statement(Program *program, int type, int line)
{
    Statement *made = NEW(Statement);
    made->type = type;
    made->line = line;
    made->home = program;
    return made;
}

static Block block(Program *program, int indent)
{
    Block statements = {0};
    while (program->index < program->line_count) {
        Line line = program->lines[program->index];
        if (line.indent < indent)
            break;
        if (line.indent > indent)
            fail(line.number, "This line is pushed in too far.");
        program->index++;
        Statement *made = statement(program, line.number, indent, line.text);
        if (made)
            PUSH(statements.items, statements.count, statements.room, made);
    }
    return statements;
}

/* The name and the value names of a 'how to' line. */
static Action *header(Program *program, int number, const char *text)
{
    const char *p, *name = leading_name(text, &p);
    if (!name || (*p && !blank((unsigned char)*p)))
        fail(number, "Write it like this: how to greet someone");
    Action *action = NEW(Action);
    action->name = check_name(name, number);
    action->home = program;
    int room = 0;
    for (p = skip_blanks(p); *p;) {
        size_t length = strcspn(p, ",");
        const char *parameter = trimmed(p, length);
        PUSH(action->parameters, action->count, room, parameter);
        p += length;
        if (*p == ',' && !*++p)
            PUSH(action->parameters, action->count, room, "");
    }
    for (int i = 0; i < action->count; i++) {
        if (!is_name(action->parameters[i]))
            fail(number, "Separate the names with commas: how to introduce name, city");
        check_name(action->parameters[i], number);
    }
    return action;
}

static void learn(Program *program, int number, int indent, const char *text)
{
    static const char *LIST_WORDS[] = {"add", "remove", "sort", "for", "put", NULL};
    if (indent != program->lines[0].indent)
        fail(number, "'how to' must start at the left edge.");
    Action *action = header(program, number, text);
    if ((program->uses_list && one_of(action->name, LIST_WORDS))
        || package_sentence(program, action->name))
        fail(number, "'%s' is already used by a package. Pick another name.", action->name);
    Action *known = find_action(program, action->name);
    if (known) {
        if (known->home != program)
            fail(number, "Package '%s' already teaches '%s'. Pick another name.",
                 known->home->name, action->name);
        fail(number, "You already taught me how to '%s'.", action->name);
    }
    program->teaching = 1;
    int loops = program->loop_depth;
    program->loop_depth = 0;
    action->body = inner_block(program, number, indent);
    PUSH(program->actions, program->action_count, program->action_room, action);
    program->teaching = 0;
    program->loop_depth = loops;
}

static void has_line(Program *program, Kind *kind, int number, const char *rest)
{
    const char *value, *name = named_value(rest, "as", &value);
    Node *start = name ? expression(program, value, number) : NULL;
    const char **names = NULL;
    int count = 0, room = 0;
    if (name)
        PUSH(names, count, room, name);
    else
        for (const char *p = rest;;) {
            size_t length = strcspn(p, ",");
            PUSH(names, count, room, trimmed(p, length));
            if (!p[length])
                break;
            p += length + 1;
        }
    for (int i = 0; i < count; i++) {
        if (!is_name(names[i]))
            fail(number, "Write it like this: has name, age");
        check_name(names[i], number);
        for (int j = 0; j < kind->has_count; j++)
            if (!strcmp(kind->has[j].name, names[i]))
                fail(number, "'%s' is listed twice.", names[i]);
        Part part = {names[i], start};
        PUSH(kind->has, kind->has_count, kind->has_room, part);
    }
}

static Action *kind_action(Kind *kind, const char *name)
{
    for (int i = 0; i < kind->action_count; i++)
        if (!strcmp(kind->actions[i]->name, name))
            return kind->actions[i];
    return NULL;
}

static void new_kind(Program *program, int number, int indent, const char *name,
                     const char *parent)
{
    static const char *BUILT_IN[] = {"number", "text", "list", "table", NULL};
    if (indent != program->lines[0].indent)
        fail(number, "'kind' must start at the left edge.");
    check_name(name, number);
    if (one_of(name, BUILT_IN) || find_kind(program, name))
        fail(number, "There is already a kind called '%s'.", name);
    Kind *kind = NEW(Kind);
    kind->name = name;
    kind->parent_name = parent;
    kind->home = program;
    kind->line = number;
    PUSH(program->kinds, program->kind_count, program->kind_room, kind);
    if (program->index >= program->line_count || program->lines[program->index].indent <= indent) {
        if (!parent)
            fail(number, "Under a kind, write its 'has' and 'how to' lines, pushed in "
                         "by 4 spaces.");
        return;
    }
    int inner = program->lines[program->index].indent;
    while (program->index < program->line_count && program->lines[program->index].indent > indent) {
        Line line = program->lines[program->index];
        if (line.indent != inner)
            fail(line.number, "This line's spacing does not match the lines above.");
        program->index++;
        if (starts(line.text, "has ")) {
            has_line(program, kind, line.number, line.text + 4);
        } else if (starts(line.text, "how to ")) {
            Action *action = header(program, line.number, line.text + 7);
            if (kind_action(kind, action->name))
                fail(line.number, "You already taught %s how to '%s'.", article(name),
                     action->name);
            program->teaching = 1;
            program->method_of = kind;
            int loops = program->loop_depth;
            program->loop_depth = 0;
            action->body = inner_block(program, line.number, inner);
            PUSH(kind->actions, kind->action_count, kind->action_room, action);
            program->teaching = 0;
            program->method_of = NULL;
            program->loop_depth = loops;
        } else {
            fail(line.number, "Inside a kind, write only 'has' and 'how to' lines.");
        }
    }
}

static Statement *condition(Program *program, int number, int indent, const char *rest)
{
    Statement *made = new_statement(program, S_IF, number);
    made->a = expression(program, rest, number);
    made->body = inner_block(program, number, indent);
    if (program->index < program->line_count) {
        Line line = program->lines[program->index];
        if (line.indent == indent && !strcmp(line.text, "otherwise")) {
            program->index++;
            made->other = inner_block(program, line.number, indent);
        } else if (line.indent == indent && starts(line.text, "otherwise if ")) {
            program->index++;
            Statement *next = condition(program, line.number, indent, line.text + 13);
            PUSH(made->other.items, made->other.count, made->other.room, next);
        }
    }
    return made;
}

static Statement *attempt(Program *program, int number, int indent)
{
    Statement *made = new_statement(program, S_TRY, number);
    made->body = inner_block(program, number, indent);
    if (program->index < program->line_count) {
        Line line = program->lines[program->index];
        const char *head = NULL;
        const char *name = called(line.text, &head);
        int plain_one = !strcmp(line.text, "if it fails");
        if (line.indent == indent && (plain_one || (name && !strcmp(head, "if it fails")))) {
            program->index++;
            made->name = plain_one ? NULL : check_name(name, line.number);
            made->other = inner_block(program, line.number, indent);
            return made;
        }
    }
    fail(number, "After a 'try' block, write 'if it fails'.");
}

static Statement *counting(Program *program, int number, int indent, const char *name,
                           const char *rest)
{
    Statement *made = new_statement(program, S_COUNT, number);
    made->name = check_name(name, number);
    const char *tail = strchr(rest, ' ');
    tail = strip(tail ? tail : "");
    Parser *parser = parser_for(program, strlen(tail) > 5 ? tail + 5 : "", number);
    made->a = either(parser);
    if (!take(parser, "to"))
        fail(number, "Write it like this: count i from 1 to 10");
    made->b = either(parser);
    made->c = take(parser, "by") ? either(parser) : constant(number_value(1, WHOLE), number);
    finish(parser);
    made->body = loop_block(program, number, indent);
    return made;
}

static Statement *choose(Program *program, int number, int indent, const char *rest)
{
    Statement *made = new_statement(program, S_CHOOSE, number);
    made->a = expression(program, rest, number);
    int inner = program->index < program->line_count ? program->lines[program->index].indent
                                                     : indent;
    while (inner > indent && program->index < program->line_count
           && program->lines[program->index].indent == inner) {
        Line line = program->lines[program->index++];
        if (starts(line.text, "when ")) {
            Way way = {0};
            way.choices = several(parser_for(program, line.text + 5, line.number));
            way.body = inner_block(program, line.number, inner);
            PUSH(made->ways, made->way_count, made->way_room, way);
        } else if (!strcmp(line.text, "otherwise") && made->way_count) {
            made->other = inner_block(program, line.number, inner);
            break;
        } else {
            fail(line.number, "Under 'choose', write 'when ...' lines, and 'otherwise' "
                              "last if you want it.");
        }
    }
    if (!made->way_count)
        fail(number, "Under 'choose', write 'when ...' lines, pushed in by 4 spaces.");
    return made;
}

static Statement *making(Program *program, int number, const char *rest)
{
    const char *head, *p, *result = called(rest, &head);
    const char *kind = result ? leading_name(head, &p) : NULL;
    if (!kind || (*p && !blank((unsigned char)*p)))
        fail(number, "Write it like this: make Dog \"Tommy\" and call it pet");
    Statement *made = new_statement(program, S_MAKE, number);
    made->name = kind;
    p = skip_blanks(p);
    if (*p)
        made->values = several(parser_for(program, p, number));
    Use use = {kind, made->values.count, number};
    PUSH(program->makes, program->make_count, program->make_room, use);
    made->result = check_name(result, number);
    return made;
}

static Statement *telling(Program *program, int number, const char *rest)
{
    Statement *made = new_statement(program, S_TELL, number);
    const char *head, *result = called(rest, &head);
    if (result) {
        rest = head;
        made->result = check_name(result, number);
    }
    const char *p = rest + 6;
    int parent = starts(rest, "parent") && blank((unsigned char)rest[6]);
    if (parent) {
        p = skip_blanks(p);
        parent = starts(p, "to") && blank((unsigned char)p[2]);
    }
    Parser *parser = parser_for(program, rest, number);
    if (parent) {
        if (!(program->method_of && program->method_of->parent_name))
            fail(number, "'tell parent' only works inside a kind that has a parent.");
        parser->at++;
    } else {
        made->a = either(parser);
    }
    if (!take(parser, "to"))
        fail(number, "Write it like this: tell pet to speak");
    made->name = field_name(parser);
    if (parser->at < parser->count)
        made->values = several(parser);
    return made;
}

static Statement *changing_part(Program *program, int number, const char *rest)
{
    Parser *parser = parser_for(program, rest, number);
    Statement *made = new_statement(program, S_SET, number);
    Node *thing;
    const char *part;
    if (take(parser, "my")) {
        thing = node(E_ME, number);
        part = field_name(parser);
    } else {
        thing = atom(parser);
        if (!take(parser, "'s"))
            fail(number, "Write it like this: change pet's age to 4");
        part = field_name(parser);
    }
    while (take(parser, "'s")) {
        thing = field(parser, thing, part);
        part = field_name(parser);
    }
    if (!take(parser, "to"))
        fail(number, "Write it like this: change pet's age to 4");
    made->a = thing;
    made->name = part;
    made->b = either(parser);
    finish(parser);
    return made;
}

/* add "milk" to shopping,  remove "milk" from shopping */
static Statement *add_or_remove(Program *program, int number, const char *rest, int type)
{
    const char *verb = type == S_ADD ? "add" : "remove", *joiner = type == S_ADD ? "to" : "from";
    Parser *parser = parser_for(program, rest, number);
    Statement *made = new_statement(program, type, number);
    made->a = either(parser);
    if (!take(parser, joiner) || peek(parser, 0)->type == T_END)
        fail(number, "Write it like this: %s \"milk\" %s shopping", verb, joiner);
    made->b = single(parser);
    finish(parser);
    return made;
}

static Statement *putting(Program *program, int number, const char *rest)
{
    static const char WAY[] = "Write it like this: put 40 for \"apple\" in prices";
    Parser *parser = parser_for(program, rest, number);
    Statement *made = new_statement(program, S_PUT, number);
    made->a = either(parser);
    if (!take(parser, "for"))
        fail(number, "%s", WAY);
    made->b = sum(parser);
    if (!take(parser, "in"))
        fail(number, "%s", WAY);
    made->c = single(parser);
    finish(parser);
    return made;
}

static Statement *sorting(Program *program, int number, const char *rest)
{
    if (!*rest)
        fail(number, "Write it like this: sort shopping");
    Statement *made = new_statement(program, S_SORT, number);
    if (is_name(rest)) {
        made->name = rest;
        made->a = node(E_READ, number);
        made->a->name = rest;
    } else {
        Parser *parser = parser_for(program, rest, number);
        made->a = single(parser);
        finish(parser);
    }
    return made;
}

static Statement *for_each(Program *program, int number, int indent, const char *rest)
{
    const char *name = NULL, *source = NULL;
    if (starts(rest, "each") && blank((unsigned char)rest[4]))
        name = named_value(skip_blanks(rest + 4), "in", &source);
    if (!name)
        fail(number, "Write it like this: for each item in shopping");
    Statement *made = new_statement(program, S_EACH, number);
    made->name = check_name(name, number);
    made->a = expression(program, source, number);
    made->body = loop_block(program, number, indent);
    return made;
}

static void use_line(Program *program, int number, int indent, const char *rest)
{
    int top = indent == program->lines[0].indent;
    for (int i = 0; i < program->index - 1; i++)
        top = top && starts(program->lines[i].text, "use ");
    if (!top)
        fail(number, "Put all 'use' lines at the very top of your program.");
    for (const char *p = rest;;) {
        size_t length = strcspn(p, ",");
        const char *name = trimmed(p, length);
        if (!strcmp(name, "list"))
            program->uses_list = 1;
        else if (!strcmp(name, "math"))
            program->uses_math = 1;
        else if (!strcmp(name, "text"))
            program->uses_text = 1;
        else if (!strcmp(name, "files"))
            program->uses_files = 1;
        else if (!strcmp(name, "time"))
            program->uses_time = 1;
        else if (!strcmp(name, "web"))
            program->uses_web = 1;
        else {   /* a package written in Plain: learn what it teaches */
            Program *package = load(program, name, number);
            for (int i = 0; i < package->action_count; i++) {
                Action *action = package->actions[i];
                if (action->home != package)
                    continue;    /* the package only borrowed it itself */
                Action *known = find_action(program, action->name);
                if (known && known->home != package)
                    fail(number, "Two packages both teach '%s'.", action->name);
                if (!known)
                    PUSH(program->actions, program->action_count, program->action_room, action);
            }
            for (int i = 0; i < package->kind_count; i++) {
                Kind *kind = package->kinds[i];
                if (kind->home != package)
                    continue;
                Kind *known = find_kind(program, kind->name);
                if (known && known->home != package)
                    fail(number, "Two packages both teach the kind '%s'.", kind->name);
                if (!known)
                    PUSH(program->kinds, program->kind_count, program->kind_room, kind);
            }
        }
        if (!p[length])
            break;
        p += length + 1;
    }
}

static Statement *statement(Program *program, int number, int indent, const char *text)
{
    static const char *NEWER[] = {"try", "stop", "skip", "fail", "while", "choose", "when", NULL};
    static const char *LIST_WORDS[] = {"add", "remove", "sort", "for", "put", NULL};
    size_t length = strcspn(text, " ");
    const char *word = copy_text(text, length), *rest = strip(text + length);
    int newer = one_of(word, NEWER) && !own_action(program, word);
    const char *p;
    Statement *made;

    if (newer && (!strcmp(text, "stop") || !strcmp(text, "skip"))) {
        if (!program->loop_depth)
            fail(number, "'%s' only works inside a loop.", text);
        return new_statement(program, !strcmp(text, "stop") ? S_STOP : S_SKIP, number);
    }
    if (newer && !strcmp(text, "try"))
        return attempt(program, number, indent);
    if (newer && !strcmp(word, "fail")) {
        if (!starts(rest, "with "))
            fail(number, "Write it like this: fail with \"Not enough money\"");
        made = new_statement(program, S_FAIL, number);
        made->a = expression(program, rest + 5, number);
        return made;
    }
    if (newer && !strcmp(word, "while")) {
        made = new_statement(program, S_WHILE, number);
        made->a = expression(program, rest, number);
        made->body = loop_block(program, number, indent);
        return made;
    }
    if (!strcmp(word, "count")) {
        const char *name = leading_name(rest, &p);
        if (name && blank((unsigned char)*p)) {
            p = skip_blanks(p);
            if (starts(p, "from") && blank((unsigned char)p[4]))
                return counting(program, number, indent, name, rest);
        }
    }
    if (newer && !strcmp(word, "choose"))
        return choose(program, number, indent, rest);
    if (newer && !strcmp(word, "when"))
        fail(number, "'when' only works under 'choose'.");

    if (!strcmp(word, "kind")) {
        const char *name = leading_name(rest, &p), *parent = NULL;
        int fits = name != NULL;
        if (fits && *p) {
            const char *q = skip_blanks(p);
            fits = q != p && starts(q, "is") && blank((unsigned char)q[2]);
            if (fits) {
                q = skip_blanks(q + 2);
                int skip = starts(q, "an") && blank((unsigned char)q[2]) ? 2
                           : q[0] == 'a' && blank((unsigned char)q[1]) ? 1 : 0;
                parent = skip ? leading_name(skip_blanks(q + skip), &p) : NULL;
                fits = parent && !*p;
            }
        }
        if (fits) {
            new_kind(program, number, indent, name, parent);
            return NULL;
        }
    }
    if (!strcmp(word, "make") && !own_action(program, "make"))
        return making(program, number, rest);
    if (!strcmp(word, "tell") && !own_action(program, "tell"))
        return telling(program, number, rest);
    if (!strcmp(word, "say")) {
        made = new_statement(program, S_SAY, number);
        made->a = expression(program, rest, number);
        return made;
    }
    if (!strcmp(word, "ask")) {
        const char *head, *name = called(rest, &head);
        if (!name || !*head)
            fail(number, "Write it like this: ask \"Your question?\" and call it answer");
        made = new_statement(program, S_ASK, number);
        made->a = expression(program, head, number);
        made->name = check_name(name, number);
        return made;
    }
    if (!strcmp(word, "remember") || !strcmp(word, "change")) {
        int change = word[0] == 'c';
        const char *joiner = change ? "to" : "as", *value;
        const char *name = named_value(rest, joiner, &value);
        if (!name && change && (starts(rest, "my ") || strstr(rest, "'s ")))
            return changing_part(program, number, rest);
        if (!name)
            fail(number, "Write it like this: %s score %s 10", word, joiner);
        made = new_statement(program, change ? S_CHANGE : S_REMEMBER, number);
        made->name = check_name(name, number);
        made->a = expression(program, value, number);
        return made;
    }
    if (!strcmp(word, "if")) {
        if (starts(rest, "it fails"))
            fail(number, "'if it fails' must come right after a 'try' block.");
        return condition(program, number, indent, rest);
    }
    if (starts(text, "otherwise"))
        fail(number, "'otherwise' must come right after an 'if' block.");
    if (!strcmp(word, "repeat")) {
        size_t size = strlen(rest);
        if (size < 6 || strcmp(rest + size - 6, " times"))
            fail(number, "Write it like this: repeat 3 times");
        made = new_statement(program, S_REPEAT, number);
        made->a = expression(program, copy_text(rest, size - 6), number);
        made->body = loop_block(program, number, indent);
        return made;
    }
    if (starts(text, "how to ")) {
        learn(program, number, indent, text + 7);
        return NULL;
    }
    if (!strcmp(word, "use")) {
        use_line(program, number, indent, rest);
        return NULL;
    }
    if (!strcmp(word, "give")) {
        if (!starts(rest, "back "))
            fail(number, "Write it like this: give back total");
        if (!program->teaching)
            fail(number, "'give back' only works inside 'how to'.");
        made = new_statement(program, S_GIVE, number);
        made->a = expression(program, rest + 5, number);
        return made;
    }
    made = package_line(program, number, indent, word, rest);
    if (made)
        return made;
    if (one_of(word, LIST_WORDS)) {
        if (program->uses_list) {
            if (!strcmp(word, "add"))
                return add_or_remove(program, number, rest, S_ADD);
            if (!strcmp(word, "remove"))
                return add_or_remove(program, number, rest, S_REMOVE);
            if (!strcmp(word, "sort"))
                return sorting(program, number, rest);
            if (!strcmp(word, "put"))
                return putting(program, number, rest);
            return for_each(program, number, indent, rest);
        }
        if (!own_action(program, word))
            fail(number, "To use '%s', add this line at the top: use list", word);
    }
    if (!is_name(word))
        fail(number, "I don't understand this line.");
    made = new_statement(program, S_CALL, number);
    made->name = word;
    const char *head, *result = called(rest, &head);
    if (result) {
        rest = head;
        made->result = check_name(result, number);
    }
    if (*rest)
        made->values = several(parser_for(program, rest, number));
    Use use = {word, made->values.count, number};
    PUSH(program->calls, program->call_count, program->call_room, use);
    return made;
}

/* ------------------------------------------------------------------- kinds */

/* Every part a thing of this kind has: the oldest parent's first. */
static void all_has(Kind *kind, Part **parts, Program ***homes, int *count)
{
    if (kind->parent)
        all_has(kind->parent, parts, homes, count);
    for (int i = 0; i < kind->has_count; i++) {
        int at = 0;
        while (at < *count && strcmp((*parts)[at].name, kind->has[i].name))
            at++;
        if (at == *count) {
            *parts = resize(*parts, (size_t)(at + 1) * sizeof(Part));
            *homes = resize(*homes, (size_t)(at + 1) * sizeof(Program *));
            ++*count;
        }
        (*parts)[at] = kind->has[i];
        (*homes)[at] = kind->home;
    }
}

static void check_program(Program *program)
{
    for (int i = 0; i < program->call_count; i++) {
        Use use = program->calls[i];
        Action *action = find_action(program, use.name);
        if (!action)
            fail(use.line, "I don't know how to '%s'.", use.name);
        if (use.count != action->count)
            fail(use.line, "'%s' needs %d value(s), but got %d.", use.name, action->count,
                 use.count);
    }
    for (int i = 0; i < program->kind_count; i++) {
        Kind *kind = program->kinds[i], *current = kind;
        const char **seen = NULL;
        int count = 0, room = 0;
        PUSH(seen, count, room, kind->name);
        while (current->parent_name && !current->parent) {
            Kind *parent = find_kind(program, current->parent_name);
            if (!parent)
                fail(current->line, "There is no kind called '%s'.", current->parent_name);
            for (int j = 0; j < count; j++)
                if (!strcmp(seen[j], parent->name))
                    fail(current->line, "'%s' cannot be its own parent.", kind->name);
            PUSH(seen, count, room, parent->name);
            current->parent = parent;
            current = parent;
        }
    }
    for (int i = 0; i < program->make_count; i++) {
        Use use = program->makes[i];
        Kind *kind = find_kind(program, use.name);
        if (!kind)
            fail(use.line, "There is no kind called '%s'.", use.name);
        Part *parts = NULL;
        Program **homes = NULL;
        int count = 0, needed = 0;
        all_has(kind, &parts, &homes, &count);
        Buffer names = {0};
        for (int j = 0; j < count; j++)
            if (!parts[j].start) {
                put(&names, needed++ ? ", " : ": ");
                put(&names, parts[j].name);
            }
        if (use.count < needed || use.count > count) {
            char *name = copy_text(article(use.name), strlen(article(use.name)));
            for (char *c = name; *c; c++)
                if ((unsigned)(((unsigned char)*c | 32) - 'a') < 26u)
                    *c = (char)(c == name ? *c & ~32 : *c | 32);
            fail(use.line, "%s needs %d value(s)%s. You gave %d.", name, needed, text_of(&names),
                 use.count);
        }
    }
}

/* ---------------------------------------------------------------- programs */

static wchar_t *to_wide(const char *text)
{
    int length = MultiByteToWideChar(CP_UTF8, 0, text, -1, NULL, 0);
    wchar_t *wide = new_bytes((size_t)length * sizeof(wchar_t));
    MultiByteToWideChar(CP_UTF8, 0, text, -1, wide, length);
    return wide;
}

static char *to_utf8(const wchar_t *wide)
{
    int length = WideCharToMultiByte(CP_UTF8, 0, wide, -1, NULL, 0, NULL, NULL);
    char *text = new_bytes((size_t)length);
    WideCharToMultiByte(CP_UTF8, 0, wide, -1, text, length, NULL, NULL);
    return text;
}

/* The whole of a file, or NULL. */
static char *slurp(const char *path, size_t *length)
{
    FILE *file = _wfopen(to_wide(path), L"rb");
    if (!file)
        return NULL;
    Buffer buffer = {0};
    char part[4096];
    size_t got;
    put(&buffer, "");
    while ((got = fread(part, 1, sizeof part, file)) > 0)
        put_bytes(&buffer, part, got);
    fclose(file);
    if (length)
        *length = buffer.length;
    return buffer.text;
}

static const char *folder_of(const char *path)
{
    const char *end = path + strlen(path);
    while (end > path && end[-1] != '\\' && end[-1] != '/' && end[-1] != ':')
        end--;
    if (end == path)
        return ".";
    return copy_text(path, (size_t)(end - path - (end[-1] != ':')));
}

/* Packages: the ones already read, and the ones carried inside a built .exe. */
typedef struct { const char *name, *source; Program *program; int ready; } Package;
static Package *packages;
static int package_count, package_room;
static int built;           /* running from inside a built .exe */
static const char *library; /* the packages folder beside plain.exe */

static Program *new_program(const char *source, const char *folder, const char *name,
                            const char *found)
{
    Program *program = NEW(Program);
    program->source = source;
    program->folder = folder;
    program->name = name;
    program->found = found;
    return program;
}

static void read_program(Program *program)
{
    const char *source = program->source;
    if (starts(source, "\xEF\xBB\xBF"))
        source += 3;
    read_lines(program, source);
    if (program->name)
        for (int i = 0; i < program->line_count; i++) {
            Line line = program->lines[i];
            if (line.indent == program->lines[0].indent && !starts(line.text, "use ")
                && !starts(line.text, "how to ") && !starts(line.text, "remember ")
                && !starts(line.text, "kind "))
                fail(line.number, "A package may only have 'use', 'remember', 'how to' and "
                                  "'kind' at the left edge.");
        }
    if (program->line_count)
        program->body = block(program, program->lines[0].indent);
    if (program->index < program->line_count)
        fail(program->lines[program->index].number,
             "This line's spacing does not match any line above.");
    check_program(program);
}

static int execute(Block *block, Scope *scope, Value *given);

static _Noreturn void inside_package(const char *name, int line)
{
    const char *where = error_line ? format(", line %d", error_line) : "";
    fail(line, "(in package '%s'%s) %s", name, where, error_message);
}

static Program *load(Program *program, const char *name, int number)
{
    Package *known = NULL;
    for (int i = 0; i < package_count; i++)
        if (!strcmp(packages[i].name, name))
            known = &packages[i];
    if (known && known->program) {
        if (!known->ready)
            fail(number, "Package '%s' ends up using itself.", name);
        return known->program;
    }
    const char *source = known ? known->source : NULL, *found = program->found;
    if (!source && !built && is_name(name)) {
        const char *places[] = {program->found, format("%s\\packages", program->found), library};
        for (int i = 0; i < 3 && !source; i++) {
            const char *base = places[i] + strlen(places[i]);
            while (base > places[i] && base[-1] != '\\' && base[-1] != '/')
                base--;
            /* A package found beside itself must be a package, not any program. */
            if (i == 0 && _stricmp(base, "packages"))
                continue;
            source = slurp(format("%s\\%s.plain", places[i], name), NULL);
            if (source)
                found = places[i];
        }
    }
    if (!source)
        fail(number, "There is no package called '%s'. Built in: math, text, list, files, time, web. To add one, put "
                     "%s.plain in a 'packages' folder beside your program.", name, name);
    int at = known ? (int)(known - packages) : package_count;
    if (!known) {
        Package entry = {name, source, NULL, 0};
        PUSH(packages, package_count, package_room, entry);
    }
    Program *package = new_program(source, program->folder, name, found);
    packages[at].program = package;

    Trap here;
    here.up = trap;
    trap = &here;
    if (TRY(here)) {
        trap = here.up;
        inside_package(name, number);
    }
    read_program(package);
    Scope scope = {&package->globals, NULL, NULL};
    Value given;
    execute(&package->body, &scope, &given);     /* its 'remember' lines */
    trap = here.up;
    packages[at].ready = 1;
    return package;
}

/* ----------------------------------------------------------------- running */

static HANDLE console(DWORD which)
{
    HANDLE handle = GetStdHandle(which);
    DWORD mode;
    return GetConsoleMode(handle, &mode) ? handle : NULL;
}

static void write_out(const char *text)
{
    HANDLE screen = console(STD_OUTPUT_HANDLE);
    if (screen) {
        wchar_t *wide = to_wide(text);
        DWORD written;
        fflush(stdout);
        for (size_t left = wcslen(wide), at = 0; left;) {
            DWORD part = left > 8000 ? 8000 : (DWORD)left;
            if (!WriteConsoleW(screen, wide + at, part, &written, NULL) || !written)
                break;
            at += written;
            left -= written;
        }
        free(wide);
    } else {
        fputs(text, stdout);
    }
}

static void say(const char *words)
{
    write_out(words);
    write_out("\n");
    fflush(stdout);
}

/* One line from the keyboard, or NULL when there are no more. */
static char *read_line(void)
{
    HANDLE keyboard = console(STD_INPUT_HANDLE);
    Buffer line = {0};
    put(&line, "");
    if (keyboard) {
        wchar_t part[512];
        DWORD got;
        Buffer wide = {0};
        do {
            if (!ReadConsoleW(keyboard, part, 512, &got, NULL) || !got)
                return NULL;
            put_bytes(&wide, (char *)part, got * sizeof(wchar_t));
        } while (part[got - 1] != L'\n');
        put_bytes(&wide, "\0", 2);
        if (((wchar_t *)wide.text)[0] == 26)     /* Ctrl+Z */
            return NULL;
        return to_utf8((wchar_t *)wide.text);
    }
    int c;
    while ((c = getchar()) != EOF && c != '\n') {
        char byte = (char)c;
        put_bytes(&line, &byte, 1);
    }
    return c == EOF && !line.length ? NULL : line.text;
}

static Value evaluate(Node *node, Scope *scope);
static Value package_value(Node *node, Scope *scope);

static _Noreturn void cannot(Node *node, Value a, Value b)
{
    fail(node->line, "I cannot do that with \"%s\" and \"%s\". "
                     "These two kinds of value do not work together.", show(a), show(b));
}

static Value arithmetic(Node *node, Value a, Value b)
{
    int op = node->op;
    if (op == E_ADD && (is_texty(a) || is_texty(b))) {
        Buffer joined = {0};
        put(&joined, show(a));
        put(&joined, show(b));
        return text_value(text_of(&joined));
    }
    if (op == E_ADD && a.kind == LIST && b.kind == LIST) {
        Group *made = NEW(Group), *x = a.p, *y = b.p;
        for (int i = 0; i < x->count; i++)
            append(made, x->items[i], x->keys[i]);
        for (int i = 0; i < y->count; i++)
            append(made, y->items[i], y->keys[i]);
        return group_value(LIST, made);
    }
    if (a.kind == BIG || b.kind == BIG)
        fail(node->line, "This number is too big.");
    if (!is_numeric(a) || !is_numeric(b))
        cannot(node, a, b);
    double x = a.n, y = b.n, result;
    int kind = a.kind == FRACTION || b.kind == FRACTION ? FRACTION : WHOLE;
    if ((op == E_DIVIDE || op == E_REMAINDER) && y == 0)
        fail(node->line, "You cannot divide by zero.");
    if (op == E_ADD)
        result = x + y;
    else if (op == E_TAKE)
        result = x - y;
    else if (op == E_TIMES)
        result = x * y;
    else if (op == E_DIVIDE) {
        result = x / y;
        kind = FRACTION;
    } else {
        result = fmod(x, y);
        if (result != 0 && (result < 0) != (y < 0))
            result += y;
    }
    if (!(fabs(result) < LIMIT))
        fail(node->line, "This number is too big.");
    return number_value(result, kind);
}

/* -1, 0 or 1: which of two things comes first. */
static int order(Node *node, Value a, Value b)
{
    if (is_numeric(a) && is_numeric(b))
        return (a.n > b.n) - (a.n < b.n);
    if (is_texty(a) && is_texty(b)) {
        int found = strcmp(a.p, b.p);
        return (found > 0) - (found < 0);
    }
    if (a.kind == BIG || b.kind == BIG)
        fail(node->line, "This number is too big.");
    cannot(node, a, b);
}

static Thing *find_field(Value value, const char *name, int line, int *at)
{
    if (value.kind != THING)
        fail(line, "\"%s\" has no '%s'. Only things made from a kind do.", show(value), name);
    Thing *thing = value.p;
    for (*at = 0; *at < thing->count; ++*at)
        if (!strcmp(thing->names[*at], name))
            return thing;
    Buffer names = {0};
    for (int i = 0; i < thing->count; i++) {
        if (i)
            put(&names, ", ");
        put(&names, thing->names[i]);
    }
    const char *kind = thing->kind->name;
    char *lower = copy_text(kind, strlen(kind));
    for (char *c = lower; *c; c++)
        if ((unsigned)((unsigned char)*c - 'A') < 26u)
            *c |= 32;
    fail(line, "%s %s has no '%s'. It has: %s.",
         strchr("aeiouAEIOU", kind[0]) ? "An" : "A", lower, name,
         thing->count ? names.text : "nothing");
}

static int is_a(Value value, const char *word)
{
    if (!strcmp(word, "number"))
        return value.kind == WHOLE || value.kind == FRACTION || value.kind == BIG;
    if (!strcmp(word, "text"))
        return value.kind == TEXT;
    if (!strcmp(word, "list"))
        return value.kind == LIST;
    if (!strcmp(word, "table"))
        return value.kind == TABLE;
    if (value.kind != THING)
        return 0;
    for (Kind *kind = ((Thing *)value.p)->kind; kind; kind = kind->parent)
        if (!strcmp(kind->name, word))
            return 1;
    return 0;
}

static Group *need_list(Value value, int line)
{
    if (value.kind != LIST)
        fail(line, "I need a list here, but got \"%s\".", show(value));
    return value.p;
}

static Group *need_table(Value value, int line)
{
    if (value.kind != TABLE)
        fail(line, "I need a table here, but got \"%s\".", show(value));
    return value.p;
}

static Value check_key(Value key, int line)
{
    if (key.kind != WHOLE && key.kind != FRACTION && !is_texty(key))
        fail(line, "A table finds things by a text or a number.");
    return key;
}

static double characters(const char *text)
{
    double count = 0;
    for (; *text; text++)
        count += ((unsigned char)*text & 0xC0) != 0x80;
    return count;
}

/* total of, average of, smallest of, largest of */
static Value of_numbers(Node *node, Value list)
{
    static const char *NAMES[] = {"total of", "average of", "smallest of", "largest of"};
    const char *name = NAMES[node->op - E_TOTAL];
    Group *items = need_list(list, node->line);
    int decimals = 0;
    for (int i = 0; i < items->count; i++) {
        int kind = items->items[i].kind;
        if (kind == BIG)
            fail(node->line, "This number is too big.");
        if (kind != WHOLE && kind != FRACTION)
            fail(node->line, "'%s' needs a list with only numbers.", name);
        decimals |= kind == FRACTION;
    }
    if (!items->count && node->op != E_TOTAL)
        fail(node->line, "'%s' needs a list that is not empty.", name);
    if (node->op == E_SMALLEST || node->op == E_LARGEST) {
        Value best = items->items[0];
        for (int i = 1; i < items->count; i++) {
            double n = items->items[i].n;
            if (node->op == E_SMALLEST ? n < best.n : n > best.n)
                best = items->items[i];
        }
        return best;
    }
    double total = 0;
    for (int i = 0; i < items->count; i++)
        total += items->items[i].n;
    if (!(fabs(total) < LIMIT))
        fail(node->line, "This number is too big.");
    if (node->op == E_AVERAGE)
        return number_value(total / items->count, FRACTION);
    return number_value(total, decimals ? FRACTION : WHOLE);
}

static unsigned long long random_bits(void)
{
    static unsigned long long state;
    if (!state) {
        LARGE_INTEGER now;
        QueryPerformanceCounter(&now);
        state = (unsigned long long)now.QuadPart ^ ((unsigned long long)GetCurrentProcessId() << 32)
                ^ 0x9E3779B97F4A7C15ULL;
    }
    state ^= state << 13;
    state ^= state >> 7;
    state ^= state << 17;
    return state;
}

static Value change_case(const char *text, DWORD how)
{
    wchar_t *wide = to_wide(text);
    int length = (int)wcslen(wide);
    if (!length)
        return text_value("");
    wchar_t *made = new_bytes((size_t)(length + 1) * sizeof(wchar_t));
    LCMapStringW(LOCALE_INVARIANT, how, wide, length, made, length);
    return text_value(to_utf8(made));
}

static Value evaluate(Node *node, Scope *scope)
{
    Value a, b;
    switch (node->op) {
    case E_VALUE:
        return node->value;
    case E_READ: {
        Value *found = find(scope, node->name);
        if (!found)
            fail(node->line, "I don't know what '%s' is. If you meant the word itself, "
                             "put it in quotes: \"%s\"", node->name, node->name);
        return *found;
    }
    case E_ME: {
        Value *found = find(scope, "me");
        if (!found)
            fail(node->line, "'me' and 'my' only work inside an action of a kind.");
        return *found;
    }
    case E_FIELD: {
        int at;
        Thing *thing = find_field(evaluate(node->a, scope), node->name, node->line, &at);
        return thing->values[at];
    }
    case E_OR:
        return answer(truth(evaluate(node->a, scope)) || truth(evaluate(node->b, scope)));
    case E_AND:
        return answer(truth(evaluate(node->a, scope)) && truth(evaluate(node->b, scope)));
    case E_NOT:
        return answer(!truth(evaluate(node->a, scope)));
    case E_IS_A:
        return answer(is_a(evaluate(node->a, scope), node->name));
    case E_BETWEEN: {
        a = evaluate(node->a, scope);
        b = evaluate(node->b, scope);
        Value high = evaluate(node->c, scope);
        return answer(order(node, a, b) >= 0 && order(node, a, high) <= 0);
    }
    case E_CONTENTS:
    case E_LINES:
    case E_EXISTS:
    case E_CURRENT_TIME:
    case E_TODAY:
        return package_value(node, scope);
    case E_EMPTY_LIST:
        return group_value(LIST, NEW(Group));
    case E_EMPTY_TABLE:
        return group_value(TABLE, NEW(Group));
    case E_LIST: {
        Group *made = NEW(Group);
        Value nothing = {0};
        for (int i = 0; i < node->items.count; i++)
            append(made, evaluate(node->items.items[i], scope), nothing);
        return group_value(LIST, made);
    }
    case E_ITEM: {
        b = evaluate(node->b, scope);
        Group *items = need_list(b, node->line);
        a = evaluate(node->a, scope);
        if ((a.kind != WHOLE && a.kind != ANSWER) || a.n < 1 || a.n > items->count)
            fail(node->line, "There is no item number %s. The list has %d.", show(a),
                 items->count);
        return items->items[(int)a.n - 1];
    }
    case E_LENGTH:
        a = evaluate(node->a, scope);
        if (a.kind == LIST || a.kind == TABLE)
            return number_value(((Group *)a.p)->count, WHOLE);
        return number_value(characters(show(a)), WHOLE);
    case E_VALUE_FOR: {
        b = evaluate(node->b, scope);
        a = check_key(evaluate(node->a, scope), node->line);
        Group *table = need_table(b, node->line);
        int at = find_key(table, a);
        if (at < 0)
            fail(node->line, "The table has nothing for \"%s\".", show(a));
        return table->items[at];
    }
    case E_TOTAL:
    case E_AVERAGE:
    case E_SMALLEST:
    case E_LARGEST:
        return of_numbers(node, evaluate(node->a, scope));
    case E_RANDOM: {
        a = evaluate(node->a, scope);
        b = evaluate(node->b, scope);
        if (a.kind != WHOLE || b.kind != WHOLE || a.n > b.n)
            fail(node->line, "A random number needs two whole numbers, smaller first.");
        unsigned long long range = (unsigned long long)(b.n - a.n) + 1;
        return number_value(a.n + (double)(random_bits() % range), WHOLE);
    }
    case E_ROUNDED:
        a = evaluate(node->a, scope);
        if (a.kind == BIG)
            fail(node->line, "This number is too big.");
        if (a.kind != WHOLE && a.kind != FRACTION)
            fail(node->line, "Only a number can be rounded.");
        return number_value(a.n >= 0 ? floor(a.n + 0.5) : -floor(0.5 - a.n), WHOLE);
    case E_CAPITALS:
        return change_case(show(evaluate(node->a, scope)), LCMAP_UPPERCASE);
    case E_SMALL:
        return change_case(show(evaluate(node->a, scope)), LCMAP_LOWERCASE);
    case E_SPLIT: {
        const char *divider = show(evaluate(node->b, scope));
        if (!*divider)
            fail(node->line, "I cannot split by an empty text.");
        const char *p = show(evaluate(node->a, scope)), *found;
        size_t length = strlen(divider);
        Group *made = NEW(Group);
        Value nothing = {0};
        while ((found = strstr(p, divider)) != NULL) {
            append(made, text_value(copy_text(p, (size_t)(found - p))), nothing);
            p = found + length;
        }
        append(made, text_value(copy_text(p, strlen(p))), nothing);
        return group_value(LIST, made);
    }
    case E_JOINED: {
        Group *items = need_list(evaluate(node->a, scope), node->line);
        const char *mark = show(evaluate(node->b, scope));
        Buffer joined = {0};
        for (int i = 0; i < items->count; i++) {
            if (i)
                put(&joined, mark);
            put(&joined, show(items->items[i]));
        }
        return text_value(text_of(&joined));
    }
    case E_KEYS: {
        Group *table = need_table(evaluate(node->a, scope), node->line);
        Group *made = NEW(Group);
        Value nothing = {0};
        for (int i = 0; i < table->count; i++)
            append(made, table->keys[i], nothing);
        return group_value(LIST, made);
    }
    }

    a = evaluate(node->a, scope);
    b = evaluate(node->b, scope);
    switch (node->op) {
    case E_EQUAL:
        return answer(equal(a, b, 0));
    case E_NOT_EQUAL:
        return answer(!equal(a, b, 0));
    case E_MORE:
        return answer(order(node, a, b) > 0);
    case E_LESS:
        return answer(order(node, a, b) < 0);
    case E_AT_LEAST:
        return answer(order(node, a, b) >= 0);
    case E_AT_MOST:
        return answer(order(node, a, b) <= 0);
    case E_HAS: {
        if (a.kind == TABLE)
            return answer(find_key(a.p, check_key(b, node->line)) >= 0);
        if (a.kind == LIST) {
            Group *items = a.p;
            for (int i = 0; i < items->count; i++)
                if (equal(items->items[i], b, 0))
                    return answer(1);
            return answer(0);
        }
        return answer(strstr(show(a), show(b)) != NULL);
    }
    }
    return arithmetic(node, a, b);
}

#include "packages.c"

/* How a run of lines ended. */
enum { ON, STOPPED, SKIPPED, GAVE };


static void perform(const char *name, Action *action, Scope *inside, Statement *line,
                    Scope *scope)
{
    Value given = {0};
    if (depth >= DEEPEST)
        fail(line->line, "'%s' keeps calling itself and never stops.", name);
    depth++;
    if (action->home->name) {
        Trap here;
        here.up = trap;
        int before = depth - 1;
        trap = &here;
        if (TRY(here)) {
            trap = here.up;
            depth = before;
            inside_package(action->home->name, line->line);
        }
        execute(&action->body, inside, &given);
        trap = here.up;
    } else {
        execute(&action->body, inside, &given);
    }
    depth--;
    if (line->result) {
        if (given.kind == NOTHING)
            fail(line->line, "'%s' did not give anything back.", name);
        store(scope->own, line->result, given);
    }
}

static void give_values(Action *action, Nodes *values, Scope *scope, Scope *inside)
{
    for (int i = 0; i < action->count; i++)
        store(inside->own, action->parameters[i], evaluate(values->items[i], scope));
}

static void call(Statement *s, Scope *scope)
{
    Action *action = find_action(s->home, s->name);
    Map own = {0};
    Scope inside = {&own, &action->home->globals, NULL};
    give_values(action, &s->values, scope, &inside);
    perform(s->name, action, &inside, s, scope);
    done_with(&own);
}

static void tell_thing(Statement *s, Scope *scope)
{
    Value thing;
    Kind *start;
    if (!s->a) {   /* tell parent to ... */
        thing = *find(scope, "me");
        start = scope->kind->parent;
    } else {
        thing = evaluate(s->a, scope);
        if (thing.kind != THING)
            fail(s->line, "I can only tell a thing made from a kind, not \"%s\".", show(thing));
        start = ((Thing *)thing.p)->kind;
    }
    Kind *kind = start;
    Action *action = NULL;
    while (kind && !(action = kind_action(kind, s->name)))
        kind = kind->parent;
    if (!action) {
        char *name = copy_text(article(start->name), strlen(article(start->name)));
        for (char *c = name; *c; c++)
            if ((unsigned)(((unsigned char)*c | 32) - 'a') < 26u)
                *c = (char)(c == name ? *c & ~32 : *c | 32);
        fail(s->line, "%s does not know how to '%s'.", name, s->name);
    }
    if (s->values.count != action->count)
        fail(s->line, "'%s' needs %d value(s), but got %d.", s->name, action->count,
             s->values.count);
    Map own = {0};
    store(&own, "me", thing);
    Scope inside = {&own, &kind->home->globals, kind};
    give_values(action, &s->values, scope, &inside);
    perform(s->name, action, &inside, s, scope);
    done_with(&own);
}

static void make(Statement *s, Scope *scope)
{
    Kind *kind = find_kind(s->home, s->name);
    Part *parts = NULL;
    Program **homes = NULL;
    int count = 0;
    all_has(kind, &parts, &homes, &count);
    Thing *thing = NEW(Thing);
    thing->kind = kind;
    thing->count = count;
    thing->names = new_bytes((size_t)count * sizeof(char *));
    thing->values = new_bytes((size_t)count * sizeof(Value));
    char *set = new_bytes((size_t)count);
    int given = 0;
    /* The values given go to the parts that need one first. */
    for (int round = 0; round < 2; round++)
        for (int i = 0; i < count && given < s->values.count; i++)
            if ((parts[i].start != NULL) == round) {
                thing->values[i] = copied(evaluate(s->values.items[given++], scope));
                set[i] = 1;
            }
    for (int i = 0; i < count; i++) {
        thing->names[i] = parts[i].name;
        if (!set[i]) {
            Scope home = {&homes[i]->globals, NULL, NULL};
            thing->values[i] = copied(evaluate(parts[i].start, &home));
        }
    }
    Value made = {THING, 0, thing};
    store(scope->own, s->result, made);
}

static int text_kinds;

static int by_value(const void *left, const void *right)
{
    const Value *a = left, *b = right;
    if (text_kinds)
        return strcmp(a->p, b->p);
    return (a->n > b->n) - (a->n < b->n);
}

static void sort_list(Statement *s, Scope *scope)
{
    if (s->name && !find(scope, s->name))
        fail(s->line, "I don't know '%s' yet. Start with: remember %s as empty list", s->name,
             s->name);
    Group *items = need_list(evaluate(s->a, scope), s->line);
    if (items->count < 2)
        return;
    int texts = 0, numbers = 0;
    for (int i = 0; i < items->count; i++) {
        texts += is_texty(items->items[i]);
        numbers += is_numeric(items->items[i]);
    }
    if (texts != items->count && numbers != items->count)
        fail(s->line, "I cannot sort a list that mixes text and numbers.");
    text_kinds = texts > 0;
    qsort(items->items, (size_t)items->count, sizeof(Value), by_value);
}

/* One turn of a loop. 0 means: leave the loop, with *how saying why. */
static int turn(Block *body, Scope *scope, Value *given, int *how)
{
    int ended = execute(body, scope, given);
    if (ended == GAVE)
        *how = GAVE;
    return ended == ON || ended == SKIPPED;
}

static int each(Statement *s, Scope *scope, Value *given)
{
    Value source = evaluate(s->a, scope), nothing = {0};
    Group *items = NEW(Group);
    if (is_texty(source)) {
        for (const char *p = source.p; *p; p += width(p))
            append(items, text_value(copy_text(p, (size_t)width(p))), nothing);
    } else {
        Group *from = source.kind == TABLE ? source.p : need_list(source, s->line);
        for (int i = 0; i < from->count; i++)
            append(items, source.kind == TABLE ? from->keys[i] : from->items[i], nothing);
    }
    int how = ON;
    for (int i = 0; i < items->count; i++) {
        store(scope->own, s->name, items->items[i]);
        looping(s->name, items->items[i]);
        if (!turn(&s->body, scope, given, &how))
            break;
    }
    looped(s->name);
    free(items->items);
    free(items->keys);
    free(items);
    return how;
}

static int whole(Value v) { return v.kind == WHOLE; }

static int run_statement(Statement *s, Scope *scope, Value *given)
{
    int how = ON;
    switch (s->type) {
    case S_SAY: {
        const char *words = show(evaluate(s->a, scope));
        if (saying)
            PUSH(saying->items, saying->count, saying->room, copy_text(words, strlen(words)));
        else
            say(words);
        break;
    }
    case S_ASK: {
        if (saying)
            fail(0, "A web page cannot use 'ask'. Use: input \"Your name\" and call it name");
        write_out(show(evaluate(s->a, scope)));
        write_out(" ");
        fflush(stdout);
        char *line = read_line();
        if (!line)
            fail(0, "I asked a question but got no answer.");
        store(scope->own, s->name, to_value(strip(line)));
        break;
    }
    case S_REMEMBER:
        store(scope->own, s->name, copied(evaluate(s->a, scope)));
        break;
    case S_CHANGE: {
        if (!find(scope, s->name))
            fail(s->line, "I don't know '%s' yet. Use 'remember' first.", s->name);
        Value new = copied(evaluate(s->a, scope));
        /* Inside an action, change the outside value if the action has none of its own. */
        *find(scope, s->name) = new;
        break;
    }
    case S_IF:
        return execute(truth(evaluate(s->a, scope)) ? &s->body : &s->other, scope, given);
    case S_REPEAT: {
        Value count = evaluate(s->a, scope);
        if ((count.kind != WHOLE && count.kind != ANSWER) || count.n < 0)
            fail(s->line, "'repeat' needs a whole number, like 3.");
        for (double i = 0; i < count.n; i++)
            if (!turn(&s->body, scope, given, &how))
                break;
        return how;
    }
    case S_WHILE:
        while (truth(evaluate(s->a, scope)))
            if (!turn(&s->body, scope, given, &how))
                break;
        return how;
    case S_COUNT: {
        Value first = evaluate(s->a, scope), last = evaluate(s->b, scope);
        Value step = evaluate(s->c, scope);
        if (!whole(first) || !whole(last) || !whole(step))
            fail(s->line, "'count' needs whole numbers.");
        if (step.n <= 0)
            fail(s->line, "The number after 'by' must be more than 0.");
        double way = last.n >= first.n ? 1 : -1;   /* down when the first is bigger */
        for (double n = first.n; (last.n - n) * way >= 0; n += step.n * way) {
            store(scope->own, s->name, number_value(n, WHOLE));
            if (site || s->home->uses_web)
                looping(s->name, number_value(n, WHOLE));
            if (!turn(&s->body, scope, given, &how))
                break;
        }
        looped(s->name);
        return how;
    }
    case S_EACH:
        return each(s, scope, given);
    case S_STOP:
        return STOPPED;
    case S_SKIP:
        return SKIPPED;
    case S_GIVE:
        *given = copied(evaluate(s->a, scope));
        return GAVE;
    case S_CALL:
        call(s, scope);
        break;
    case S_CHOOSE: {
        Value value = evaluate(s->a, scope);
        for (int i = 0; i < s->way_count; i++)
            for (int j = 0; j < s->ways[i].choices.count; j++)
                if (equal(value, evaluate(s->ways[i].choices.items[j], scope), 0))
                    return execute(&s->ways[i].body, scope, given);
        return execute(&s->other, scope, given);
    }
    case S_TRY: {
        Trap here;
        here.up = trap;
        int before = depth;
        trap = &here;
        if (TRY(here)) {
            trap = here.up;
            depth = before;
            if (s->name)
                store(scope->own, s->name, text_value(error_message));
            return execute(&s->other, scope, given);
        }
        how = execute(&s->body, scope, given);
        trap = here.up;
        return how;
    }
    case S_FAIL:
        raise_again(show(evaluate(s->a, scope)), s->line);
    case S_MAKE:
        make(s, scope);
        break;
    case S_TELL:
        tell_thing(s, scope);
        break;
    case S_SET: {
        int at;
        Thing *thing = find_field(evaluate(s->a, scope), s->name, s->line, &at);
        thing->values[at] = copied(evaluate(s->b, scope));
        break;
    }
    case S_ADD: {
        Value item = evaluate(s->a, scope), target = evaluate(s->b, scope), nothing = {0};
        append(need_list(target, s->line), item, nothing);
        break;
    }
    case S_REMOVE: {
        Value item = evaluate(s->a, scope), target = evaluate(s->b, scope);
        Group *group;
        int at = -1;
        if (target.kind == TABLE) {
            group = target.p;
            at = find_key(group, check_key(item, s->line));
            if (at < 0)
                fail(s->line, "\"%s\" is not in the table.", show(item));
        } else {
            group = need_list(target, s->line);
            for (int i = 0; i < group->count && at < 0; i++)
                if (equal(group->items[i], item, 0))
                    at = i;
            if (at < 0)
                fail(s->line, "\"%s\" is not in the list.", show(item));
        }
        size_t after = (size_t)(group->count - at - 1) * sizeof(Value);
        memmove(group->items + at, group->items + at + 1, after);
        memmove(group->keys + at, group->keys + at + 1, after);
        group->count--;
        break;
    }
    case S_SORT:
        sort_list(s, scope);
        break;
    case S_SAVE:
        save_file(s, scope);
        break;
    case S_WAIT:
        wait_seconds(s, scope);
        break;
    case S_PAGE:
    case S_SHOW:
    case S_BULLETS:
    case S_INPUT:
    case S_BUTTON:
        web_statement(s, scope);
        break;
    case S_PUT: {
        Value target = evaluate(s->c, scope);
        if (target.kind != TABLE)
            fail(s->line, "I can only put things in a table. Start with: "
                          "remember prices as empty table");
        Value item = copied(evaluate(s->a, scope));
        Value key = check_key(evaluate(s->b, scope), s->line);
        int at = find_key(target.p, key);
        if (at >= 0)
            ((Group *)target.p)->items[at] = item;
        else
            append(target.p, item, key);
        break;
    }
    }
    return ON;
}

static int machine = 1;   /* --no-machine switches the generator off */

#include "machine.c"

static int execute(Block *block, Scope *scope, Value *given)
{
    if (machine) {
        if (!block->code)
            block->code = (void *)compile(block);
        if (block->code)
            return ((Compiled)block->code)(scope, given);
    }
    for (int i = 0; i < block->count; i++) {
        int how = run_statement(block->items[i], scope, given);
        if (how != ON)
            return how;
    }
    return ON;
}

/* ------------------------------------------------------------------- start */

/* A built .exe is plain.exe with the program written after its end:
   each file as  name \0 length \0 text,  then the total length and this mark. */
#define MARK "PLAINPRG"

static const char *own_path(void)
{
    static wchar_t path[32768];
    GetModuleFileNameW(NULL, path, 32768);
    return to_utf8(path);
}

/* The program carried by this .exe, or NULL. *tool gets the size without it. */
static const char *carried(const char *file, size_t length, size_t *tool)
{
    *tool = length;
    if (length < 16 || memcmp(file + length - 8, MARK, 8))
        return NULL;
    unsigned long long size;
    memcpy(&size, file + length - 16, 8);
    if (size > length - 16)
        return NULL;
    *tool = length - 16 - (size_t)size;
    const char *p = file + *tool, *end = file + length - 16, *main_source = NULL;
    while (p < end) {
        const char *name = p;
        p += strlen(p) + 1;
        size_t text = (size_t)strtoull(p, NULL, 10);
        p += strlen(p) + 1;
        const char *source = copy_text(p, text);
        p += text;
        if (!main_source) {
            main_source = source;
        } else {
            Package entry = {copy_text(name, strlen(name)), source, NULL, 0};
            PUSH(packages, package_count, package_room, entry);
        }
    }
    return main_source;
}

static void carry(Buffer *out, const char *name, const char *source)
{
    put_bytes(out, name, strlen(name) + 1);
    char *length = format("%zu", strlen(source));
    put_bytes(out, length, strlen(length) + 1);
    put(out, source);
}

static void build(const char *path, Program *program)
{
    size_t length = strlen(path), tool, size;
    const char *dot = strrchr(path, '.');
    if (dot && !strchr(dot, '\\') && !strchr(dot, '/'))
        length = (size_t)(dot - path);
    const char *made = format("%.*s.exe", (int)length, path);
    char *file = slurp(own_path(), &size);
    if (!file)
        fail(0, "I cannot read plain.exe itself.");
    carried(file, size, &tool);

    Buffer out = {0};
    carry(&out, "", program->source);
    for (int i = 0; i < package_count; i++)
        carry(&out, packages[i].name, packages[i].source);
    unsigned long long total = out.length;

    FILE *exe = _wfopen(to_wide(made), L"wb");
    if (!exe)
        fail(0, "I cannot write %s. Is it still running?", made);
    fwrite(file, 1, tool, exe);
    fwrite(out.text, 1, out.length, exe);
    fwrite(&total, 1, 8, exe);
    fwrite(MARK, 1, 8, exe);
    if (fclose(exe))
        fail(0, "I cannot write %s.", made);
    say(format("Built %s", made));
}

static const char HELP[] =
    "Plain " VERSION ": a small programming language written in simple English.\n"
    "\n"
    "Run a program:    plain hello.plain\n"
    "Make an .exe:     plain build hello.plain";

int wmain(int count, wchar_t **arguments)
{
    _setmode(_fileno(stdin), _O_BINARY);
    Trap top;
    top.up = NULL;
    trap = &top;
    if (TRY(top)) {
        if (error_line)
            say(format("Problem on line %d: %s", error_line, error_message));
        else
            say(format("Problem: %s", error_message));
        return 1;
    }

    int open_browser = 1;
    for (int i = 1; i < count; i++)
        if (!wcscmp(arguments[i], L"--no-browser") || !wcscmp(arguments[i], L"--no-machine")) {
            if (arguments[i][5] == L'b')
                open_browser = 0;
            else
                machine = 0;
            memmove(arguments + i, arguments + i + 1, (size_t)(count - i) * sizeof *arguments);
            count--, i--;
        }

    size_t size = 0, tool;
    const char *self = own_path();
    library = format("%s\\packages", folder_of(self));
    char *file = slurp(self, &size);
    const char *source = file ? carried(file, size, &tool) : NULL;
    const char *path = self;
    int building = 0;
    if (source) {
        built = 1;
    } else {
        if (count == 3 && !wcscmp(arguments[1], L"build"))
            building = 1;
        else if (count != 2 || !wcscmp(arguments[1], L"help") || arguments[1][0] == L'-') {
            say(HELP);
            return count == 2 ? 0 : 2;
        }
        path = to_utf8(arguments[count - 1]);
        source = slurp(path, NULL);
        if (!source)
            fail(0, "I cannot open %s", path);
        if (MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, source, -1, NULL, 0) == 0)
            fail(0, "I cannot open %s: it is not a text file.", path);
    }
    const char *folder = folder_of(path);
    Program *program = new_program(source, folder, NULL, folder);
    read_program(program);
    if (building) {
        build(path, program);
        return 0;
    }
    Scope scope = {&program->globals, NULL, NULL};
    Value given;
    execute(&program->body, &scope, &given);
    if (site)
        serve(open_browser);
    return 0;
}
