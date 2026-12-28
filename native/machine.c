/* Machine code: a block of Plain lines is turned into the processor's own
   instructions the first time it runs. Included by plain.c.

   Turned into instructions here: numbers, sums, comparisons, and/or/not,
   remember, change, if, while, repeat, count, stop, skip and give.
   Every other line, and any value that is not a plain number where a number is
   quick to handle, calls back into the C code that the rest of plain.exe is
   made of, so both ways give the same answers and the same messages.

   Windows on a 64-bit Intel or AMD processor only. */

/* ------------------------------------------------ helpers the code calls */

/* Where a name was last found, so it is not searched for again. */
typedef struct { const char *stored; int index; const char *name; } Spot;

static void fill_spot(Spot *spot, Scope *scope)
{
    Map *own = scope->own;
    for (int i = 0; i < own->count; i++)
        if (!strcmp(own->names[i], spot->name)) {
            spot->index = i;
            spot->stored = own->names[i];
            return;
        }
}

static void jit_eval(Value *out, Node *node, Scope *scope) { *out = evaluate(node, scope); }

static void jit_read(Value *out, Node *node, Scope *scope, Spot *spot)
{
    *out = evaluate(node, scope);
    fill_spot(spot, scope);
}

static void jit_store(Spot *spot, Scope *scope, Value *value)
{
    store(scope->own, spot->name, copied(*value));
    fill_spot(spot, scope);
}

static void jit_change_check(Scope *scope, Statement *s)
{
    if (!find(scope, s->name))
        fail(s->line, "I don't know '%s' yet. Use 'remember' first.", s->name);
}

static void jit_change(Spot *spot, Scope *scope, Value *value)
{
    Value made = copied(*value);
    *find(scope, spot->name) = made;
    fill_spot(spot, scope);
}

static void jit_arithmetic(Value *out, Node *node, Value *a, Value *b)
{
    *out = arithmetic(node, *a, *b);
}

static void jit_compare(Value *out, Node *node, Value *a, Value *b)
{
    int yes;
    if (node->op == E_EQUAL || node->op == E_NOT_EQUAL)
        yes = equal(*a, *b, 0) == (node->op == E_EQUAL);
    else {
        int way = order(node, *a, *b);
        yes = node->op == E_MORE ? way > 0 : node->op == E_LESS ? way < 0
              : node->op == E_AT_LEAST ? way >= 0 : way <= 0;
    }
    *out = answer(yes);
}

static int jit_truth(Value *v) { return truth(*v); }

static int jit_run(Statement *s, Scope *scope, Value *given)
{
    return run_statement(s, scope, given);
}

static void jit_give(Value *given, Value *value) { *given = copied(*value); }

static void jit_repeat_check(Value *count, Statement *s)
{
    if ((count->kind != WHOLE && count->kind != ANSWER) || count->n < 0)
        fail(s->line, "'repeat' needs a whole number, like 3.");
}

typedef struct { double n, step, last, way; } Counter;

/* first, last and step sit in three temporaries in a row. */
static void jit_count_start(Statement *s, char *values, Counter *counter)
{
    Value first = *(Value *)values, last = *(Value *)(values + 32), step = *(Value *)(values + 64);
    if (!whole(first) || !whole(last) || !whole(step))
        fail(s->line, "'count' needs whole numbers.");
    if (step.n <= 0)
        fail(s->line, "The number after 'by' must be more than 0.");
    counter->n = first.n;
    counter->last = last.n;
    counter->way = last.n >= first.n ? 1 : -1;
    counter->step = step.n * counter->way;
}

static void jit_looping(Statement *s, double *n)
{
    if (site || s->home->uses_web)
        looping(s->name, number_value(*n, WHOLE));
}

static void jit_looped(Statement *s) { looped(s->name); }

/* ------------------------------------------------ writing instructions */

enum { RAX, RCX, RDX, RBX, RSP, RBP, RSI, RDI, R8, R9, R10, R11 };

/* Conditions, as the processor numbers them. */
enum { BELOW = 2, NOT_BELOW, SAME, DIFFERENT, NOT_ABOVE, ABOVE, ALWAYS, NOT_SIGNED = 9 };

typedef struct { int *at; int count, room; } Jumps;

typedef struct Loop {
    Jumps stops, skips;
    Statement *counting;       /* set for 'count', which has something to tidy */
    struct Loop *up;
} Loop;

typedef struct {
    unsigned char *bytes;
    int length, room;
    int temporaries;           /* the most in use at once */
    Jumps leaves;              /* jumps to the end of the whole block */
} Code;

static const double NUMBERS[] = {LIMIT, -LIMIT, 1.0};

static void put_byte(Code *c, int value)
{
    if (c->length == c->room) {
        c->room = c->room * 2 + 256;
        c->bytes = resize(c->bytes, (size_t)c->room);
    }
    c->bytes[c->length++] = (unsigned char)value;
}

static void word32(Code *c, unsigned value)
{
    for (int i = 0; i < 4; i++)
        put_byte(c, value >> (8 * i) & 255);
}

/* An instruction between a register and memory at [base + offset]. */
static void memory(Code *c, int prefix, int wide, int two, int op, int reg, int base, int offset)
{
    if (prefix)
        put_byte(c, prefix);
    int rex = 0x40 | wide << 3 | (reg >> 3) << 2 | base >> 3;
    if (rex != 0x40)
        put_byte(c, rex);
    if (two)
        put_byte(c, 0x0F);
    put_byte(c, op);
    put_byte(c, 0x80 | (reg & 7) << 3 | (base & 7));
    if ((base & 7) == RSP)
        put_byte(c, 0x24);
    word32(c, (unsigned)offset);
}

static void load64(Code *c, int reg, int base, int offset) { memory(c, 0, 1, 0, 0x8B, reg, base, offset); }
static void store64(Code *c, int base, int offset, int reg) { memory(c, 0, 1, 0, 0x89, reg, base, offset); }
static void load32(Code *c, int reg, int base, int offset) { memory(c, 0, 0, 0, 0x8B, reg, base, offset); }
static void store32(Code *c, int base, int offset, int reg) { memory(c, 0, 0, 0, 0x89, reg, base, offset); }
static void address(Code *c, int reg, int base, int offset) { memory(c, 0, 1, 0, 0x8D, reg, base, offset); }

static void set32(Code *c, int base, int offset, int value)
{
    memory(c, 0, 0, 0, 0xC7, 0, base, offset);
    word32(c, (unsigned)value);
}

static void set64(Code *c, int base, int offset, int value)
{
    memory(c, 0, 1, 0, 0xC7, 0, base, offset);
    word32(c, (unsigned)value);
}

/* Decimal numbers: movsd 0x10, 0x11; add 0x58; times 0x59; take 0x5C; divide 0x5E. */
static void decimal(Code *c, int op, int xmm, int base, int offset)
{
    memory(c, 0xF2, 0, 1, op, xmm, base, offset);
}

static void compare_decimal(Code *c, int xmm, int base, int offset)
{
    memory(c, 0x66, 0, 1, 0x2E, xmm, base, offset);
}

static void load_address(Code *c, int reg, const void *value)
{
    unsigned long long bits = (unsigned long long)value;
    put_byte(c, 0x48 | reg >> 3);
    put_byte(c, 0xB8 + (reg & 7));
    for (int i = 0; i < 8; i++)
        put_byte(c, (int)(bits >> (8 * i) & 255));
}

static void move(Code *c, int to, int from)
{
    put_byte(c, 0x48 | (from >> 3) << 2 | to >> 3);
    put_byte(c, 0x89);
    put_byte(c, 0xC0 | (from & 7) << 3 | (to & 7));
}

static void number_in_eax(Code *c, int value) { put_byte(c, 0xB8); word32(c, (unsigned)value); }

static void call_c(Code *c, const void *function)
{
    load_address(c, RAX, function);
    put_byte(c, 0xFF);
    put_byte(c, 0xD0);
}

/* A jump whose target is filled in later; returns where to fill it. */
static int jump(Code *c, int condition)
{
    if (condition == ALWAYS)
        put_byte(c, 0xE9);
    else {
        put_byte(c, 0x0F);
        put_byte(c, 0x80 + condition);
    }
    word32(c, 0);
    return c->length - 4;
}

static void land_at(Code *c, int from, int to)
{
    int distance = to - (from + 4);
    memcpy(c->bytes + from, &distance, 4);
}

static void land(Code *c, int from) { land_at(c, from, c->length); }

static void jump_back(Code *c, int to) { land_at(c, jump(c, ALWAYS), to); }

static void keep(Jumps *jumps, int at) { PUSH(jumps->at, jumps->count, jumps->room, at); }

static void land_all(Code *c, Jumps *jumps, int to)
{
    for (int i = 0; i < jumps->count; i++)
        land_at(c, jumps->at[i], to);
    free(jumps->at);
    jumps->at = NULL;
    jumps->count = jumps->room = 0;
}

/* ------------------------------------------------ values */

/* Temporaries live on the stack, 32 bytes apart, above the 32 that a call needs. */
static int temporary(Code *c, int slot)
{
    if (slot + 1 > c->temporaries)
        c->temporaries = slot + 1;
    return 32 + 32 * slot;
}

#define KIND(at) ((at) + (int)offsetof(Value, kind))
#define NUM(at) ((at) + (int)offsetof(Value, n))
#define PTR(at) ((at) + (int)offsetof(Value, p))

static void copy_value(Code *c, int to_base, int to, int from_base, int from)
{
    for (int i = 0; i < (int)sizeof(Value); i += 8) {
        load64(c, R10, from_base, from + i);
        store64(c, to_base, to + i, R10);
    }
}

/* Leaves the address of the remembered value in rax, or jumps to a miss. */
static void find_quickly(Code *c, Spot *spot, int *miss1, int *miss2, int *miss3)
{
    load_address(c, R11, spot);
    load64(c, RDX, RBX, offsetof(Scope, own));
    load32(c, RCX, R11, offsetof(Spot, index));
    put_byte(c, 0x48), put_byte(c, 0x85), put_byte(c, 0xD2);                  /* test rdx, rdx */
    *miss1 = jump(c, SAME);
    memory(c, 0, 0, 0, 0x3B, RCX, RDX, offsetof(Map, count));     /* cmp ecx, count */
    *miss2 = jump(c, NOT_BELOW);
    load64(c, RAX, RDX, offsetof(Map, names));
    put_byte(c, 0x48), put_byte(c, 0x8B), put_byte(c, 0x04), put_byte(c, 0xC8);   /* mov rax, [rax+rcx*8] */
    memory(c, 0, 1, 0, 0x3B, RAX, R11, offsetof(Spot, stored));   /* cmp rax, stored */
    *miss3 = jump(c, DIFFERENT);
    put_byte(c, 0x48), put_byte(c, 0x8D), put_byte(c, 0x0C), put_byte(c, 0x49);   /* lea rcx, [rcx+rcx*2] */
    load64(c, RAX, RDX, offsetof(Map, values));
    put_byte(c, 0x48), put_byte(c, 0x8D), put_byte(c, 0x04), put_byte(c, 0xC8);   /* lea rax, [rax+rcx*8] */
}

static Spot *new_spot(const char *name)
{
    Spot *spot = NEW(Spot);
    spot->name = name;
    return spot;
}

/* Jumps away when the value in the temporary is not a number or yes/no. */
static int unless_numeric(Code *c, int at)
{
    load32(c, RAX, RSP, KIND(at));
    put_byte(c, 0xFF), put_byte(c, 0xC8);                  /* dec eax */
    put_byte(c, 0x83), put_byte(c, 0xF8), put_byte(c, 2);      /* cmp eax, 2 */
    return jump(c, ABOVE);
}

static void four_arguments(Code *c, int out, Node *node, int a, int b)
{
    address(c, RCX, RSP, out);
    load_address(c, RDX, node);
    address(c, R8, RSP, a);
    address(c, R9, RSP, b);
}

static void value_of(Code *c, Node *node, int slot);
static void unless(Code *c, Node *node, int slot, Jumps *no);

static void write_sum(Code *c, Node *node, int slot)
{
    value_of(c, node->a, slot);
    value_of(c, node->b, slot + 1);
    int a = temporary(c, slot), b = temporary(c, slot + 1);
    Jumps slow = {0};
    if (node->op != E_REMAINDER) {
        keep(&slow, unless_numeric(c, a));
        keep(&slow, unless_numeric(c, b));
        load_address(c, R11, NUMBERS);
        if (node->op == E_DIVIDE) {
            put_byte(c, 0x66), put_byte(c, 0x0F), put_byte(c, 0xEF), put_byte(c, 0xC9);   /* xmm1 = 0 */
            compare_decimal(c, 1, RSP, NUM(b));
            keep(&slow, jump(c, SAME));
        }
        decimal(c, 0x10, 0, RSP, NUM(a));
        decimal(c, node->op == E_ADD ? 0x58 : node->op == E_TAKE ? 0x5C
                   : node->op == E_TIMES ? 0x59 : 0x5E, 0, RSP, NUM(b));
        decimal(c, 0x10, 1, R11, 0);
        put_byte(c, 0x66), put_byte(c, 0x0F), put_byte(c, 0x2E), put_byte(c, 0xC8);       /* LIMIT ? xmm0 */
        keep(&slow, jump(c, NOT_ABOVE));
        compare_decimal(c, 0, R11, 8);             /* xmm0 ? -LIMIT */
        keep(&slow, jump(c, NOT_ABOVE));
        if (node->op == E_DIVIDE)
            set32(c, RSP, KIND(a), FRACTION);
        else {
            load32(c, RAX, RSP, KIND(a));
            put_byte(c, 0x83), put_byte(c, 0xF8), put_byte(c, FRACTION);
            int first = jump(c, SAME);
            load32(c, RAX, RSP, KIND(b));
            put_byte(c, 0x83), put_byte(c, 0xF8), put_byte(c, FRACTION);
            int second = jump(c, SAME);
            number_in_eax(c, WHOLE);
            int decided = jump(c, ALWAYS);
            land(c, first);
            land(c, second);
            number_in_eax(c, FRACTION);
            land(c, decided);
            store32(c, RSP, KIND(a), RAX);
        }
        decimal(c, 0x11, 0, RSP, NUM(a));
        set64(c, RSP, PTR(a), 0);
    }
    if (node->op == E_REMAINDER) {
        /* Two whole numbers: the processor's own division, with the answer
           taking the sign of the second number. */
        for (int i = 0; i < 2; i++) {
            load32(c, RAX, RSP, KIND(i ? b : a));
            put_byte(c, 0x83), put_byte(c, 0xF8), put_byte(c, WHOLE);
            keep(&slow, jump(c, DIFFERENT));
        }
        memory(c, 0xF2, 1, 1, 0x2C, RAX, RSP, NUM(a));        /* to a 64-bit number */
        memory(c, 0xF2, 1, 1, 0x2C, RCX, RSP, NUM(b));
        put_byte(c, 0x48), put_byte(c, 0x85), put_byte(c, 0xC9);      /* test rcx, rcx */
        keep(&slow, jump(c, SAME));
        put_byte(c, 0x48), put_byte(c, 0x99);                         /* cqo */
        put_byte(c, 0x48), put_byte(c, 0xF7), put_byte(c, 0xF9);      /* idiv rcx */
        put_byte(c, 0x48), put_byte(c, 0x85), put_byte(c, 0xD2);      /* test rdx, rdx */
        int exact = jump(c, SAME);
        move(c, RAX, RDX);
        put_byte(c, 0x48), put_byte(c, 0x31), put_byte(c, 0xC8);      /* xor rax, rcx */
        int same_sign = jump(c, NOT_SIGNED);
        put_byte(c, 0x48), put_byte(c, 0x01), put_byte(c, 0xCA);      /* add rdx, rcx */
        land(c, exact);
        land(c, same_sign);
        put_byte(c, 0xF2), put_byte(c, 0x48), put_byte(c, 0x0F), put_byte(c, 0x2A), put_byte(c, 0xC2);  /* xmm0 = rdx */
        decimal(c, 0x11, 0, RSP, NUM(a));
        set64(c, RSP, PTR(a), 0);
    }
    int done = jump(c, ALWAYS);
    land_all(c, &slow, c->length);
    four_arguments(c, a, node, a, b);
    call_c(c, jit_arithmetic);
    land(c, done);
}

/* Jumps to 'no' when the comparison is false. */
static void unless_compared(Code *c, Node *node, int slot, Jumps *no)
{
    value_of(c, node->a, slot);
    value_of(c, node->b, slot + 1);
    int a = temporary(c, slot), b = temporary(c, slot + 1);
    int false_when = node->op == E_MORE ? NOT_ABOVE : node->op == E_LESS ? NOT_BELOW
                     : node->op == E_AT_LEAST ? BELOW : node->op == E_AT_MOST ? ABOVE
                     : node->op == E_EQUAL ? DIFFERENT : SAME;
    int slow1 = unless_numeric(c, a), slow2 = unless_numeric(c, b);
    decimal(c, 0x10, 0, RSP, NUM(a));
    compare_decimal(c, 0, RSP, NUM(b));
    keep(no, jump(c, false_when));
    int yes = jump(c, ALWAYS);
    land(c, slow1);
    land(c, slow2);
    four_arguments(c, a, node, a, b);
    call_c(c, jit_compare);
    put_byte(c, 0x66), put_byte(c, 0x0F), put_byte(c, 0xEF), put_byte(c, 0xC9);   /* xmm1 = 0 */
    compare_decimal(c, 1, RSP, NUM(a));
    keep(no, jump(c, SAME));
    land(c, yes);
}

static int is_comparison(int op) { return op >= E_EQUAL && op <= E_AT_MOST; }

/* Runs on when the value counts as yes, and jumps to 'no' when it does not. */
static void unless(Code *c, Node *node, int slot, Jumps *no)
{
    if (is_comparison(node->op)) {
        unless_compared(c, node, slot, no);
    } else if (node->op == E_AND) {
        unless(c, node->a, slot, no);
        unless(c, node->b, slot, no);
    } else if (node->op == E_OR) {
        Jumps second = {0};
        unless(c, node->a, slot, &second);
        int yes = jump(c, ALWAYS);
        land_all(c, &second, c->length);
        unless(c, node->b, slot, no);
        land(c, yes);
    } else if (node->op == E_NOT) {
        Jumps inside = {0};
        unless(c, node->a, slot, &inside);
        keep(no, jump(c, ALWAYS));
        land_all(c, &inside, c->length);
    } else {
        value_of(c, node, slot);
        int at = temporary(c, slot);
        int other = unless_numeric(c, at);
        put_byte(c, 0x66), put_byte(c, 0x0F), put_byte(c, 0xEF), put_byte(c, 0xC9);   /* xmm1 = 0 */
        compare_decimal(c, 1, RSP, NUM(at));
        keep(no, jump(c, SAME));
        int yes = jump(c, ALWAYS);
        land(c, other);
        address(c, RCX, RSP, at);
        call_c(c, jit_truth);
        put_byte(c, 0x85), put_byte(c, 0xC0);                              /* test eax, eax */
        keep(no, jump(c, SAME));
        land(c, yes);
    }
}

/* Puts the value of an expression into a temporary. */
static void value_of(Code *c, Node *node, int slot)
{
    int at = temporary(c, slot);
    switch (node->op) {
    case E_VALUE:
        load_address(c, RAX, &node->value);
        copy_value(c, RSP, at, RAX, 0);
        return;
    case E_READ: {
        Spot *spot = new_spot(node->name);
        int miss1, miss2, miss3;
        find_quickly(c, spot, &miss1, &miss2, &miss3);
        copy_value(c, RSP, at, RAX, 0);
        int done = jump(c, ALWAYS);
        land(c, miss1);
        land(c, miss2);
        land(c, miss3);
        address(c, RCX, RSP, at);
        load_address(c, RDX, node);
        move(c, R8, RBX);
        load_address(c, R9, spot);
        call_c(c, jit_read);
        land(c, done);
        return;
    }
    case E_ADD:
    case E_TAKE:
    case E_TIMES:
    case E_DIVIDE:
    case E_REMAINDER:
        write_sum(c, node, slot);
        return;
    case E_EQUAL:
    case E_NOT_EQUAL:
    case E_MORE:
    case E_LESS:
    case E_AT_LEAST:
    case E_AT_MOST:
    case E_AND:
    case E_OR:
    case E_NOT: {
        Jumps no = {0};
        unless(c, node, slot, &no);
        set32(c, RSP, KIND(at), ANSWER);
        set32(c, RSP, NUM(at), 0);
        set32(c, RSP, NUM(at) + 4, 0x3FF00000);    /* the number 1 */
        set64(c, RSP, PTR(at), 0);
        int done = jump(c, ALWAYS);
        land_all(c, &no, c->length);
        set32(c, RSP, KIND(at), ANSWER);
        set64(c, RSP, NUM(at), 0);
        set64(c, RSP, PTR(at), 0);
        land(c, done);
        return;
    }
    default:
        address(c, RCX, RSP, at);
        load_address(c, RDX, node);
        move(c, R8, RBX);
        call_c(c, jit_eval);
        return;
    }
}

/* ------------------------------------------------ lines */

/* Stores the temporary under a name. 'change' looks outside the action too. */
static void put_away(Code *c, Spot *spot, int slot, int change)
{
    int at = temporary(c, slot);
    int miss1, miss2, miss3;
    load32(c, RAX, RSP, KIND(at));
    put_byte(c, 0x83), put_byte(c, 0xF8), put_byte(c, LIST);
    int list = jump(c, SAME);                       /* a list must be copied */
    find_quickly(c, spot, &miss1, &miss2, &miss3);
    copy_value(c, RAX, 0, RSP, at);
    int done = jump(c, ALWAYS);
    land(c, list);
    land(c, miss1);
    land(c, miss2);
    land(c, miss3);
    load_address(c, RCX, spot);
    move(c, RDX, RBX);
    address(c, R8, RSP, at);
    call_c(c, change ? (const void *)jit_change : (const void *)jit_store);
    land(c, done);
}

/* 'give': tidy the loops being left, then leave the block. */
static void give_back(Code *c, Loop *loop)
{
    for (; loop; loop = loop->up)
        if (loop->counting) {
            load_address(c, RCX, loop->counting);
            call_c(c, jit_looped);
        }
    number_in_eax(c, GAVE);
    keep(&c->leaves, jump(c, ALWAYS));
}

static void write_lines(Code *c, Block *block, Loop *loop, int slot);

static void write_line(Code *c, Statement *s, Loop *loop, int slot)
{
    switch (s->type) {
    case S_REMEMBER:
        value_of(c, s->a, slot);
        put_away(c, new_spot(s->name), slot, 0);
        return;
    case S_CHANGE: {
        Spot *spot = new_spot(s->name);
        int miss1, miss2, miss3;
        find_quickly(c, spot, &miss1, &miss2, &miss3);   /* found: it exists */
        int known = jump(c, ALWAYS);
        land(c, miss1);
        land(c, miss2);
        land(c, miss3);
        move(c, RCX, RBX);
        load_address(c, RDX, s);
        call_c(c, jit_change_check);
        land(c, known);
        value_of(c, s->a, slot);
        put_away(c, spot, slot, 1);
        return;
    }
    case S_IF: {
        Jumps no = {0};
        unless(c, s->a, slot, &no);
        write_lines(c, &s->body, loop, slot);
        int done = jump(c, ALWAYS);
        land_all(c, &no, c->length);
        write_lines(c, &s->other, loop, slot);
        land(c, done);
        return;
    }
    case S_WHILE: {
        Loop inner = {{0}, {0}, NULL, loop};
        Jumps no = {0};
        int top = c->length;
        unless(c, s->a, slot, &no);
        write_lines(c, &s->body, &inner, slot);
        jump_back(c, top);
        land_all(c, &inner.skips, top);
        land_all(c, &inner.stops, c->length);
        land_all(c, &no, c->length);
        return;
    }
    case S_REPEAT: {
        Loop inner = {{0}, {0}, NULL, loop};
        value_of(c, s->a, slot);
        int count = temporary(c, slot), i = temporary(c, slot + 1);
        address(c, RCX, RSP, count);
        load_address(c, RDX, s);
        call_c(c, jit_repeat_check);
        set64(c, RSP, i, 0);
        int top = c->length;
        decimal(c, 0x10, 0, RSP, i);
        compare_decimal(c, 0, RSP, NUM(count));
        int end = jump(c, NOT_BELOW);
        write_lines(c, &s->body, &inner, slot + 2);
        land_all(c, &inner.skips, c->length);
        decimal(c, 0x10, 0, RSP, i);
        load_address(c, R11, NUMBERS);
        decimal(c, 0x58, 0, R11, 16);
        decimal(c, 0x11, 0, RSP, i);
        jump_back(c, top);
        land(c, end);
        land_all(c, &inner.stops, c->length);
        return;
    }
    case S_COUNT: {
        Loop inner = {{0}, {0}, s, loop};
        value_of(c, s->a, slot);
        value_of(c, s->b, slot + 1);
        value_of(c, s->c, slot + 2);
        int counter = temporary(c, slot + 3), value = temporary(c, slot + 4);
        int n = counter + (int)offsetof(Counter, n);
        load_address(c, RCX, s);
        address(c, RDX, RSP, temporary(c, slot));
        address(c, R8, RSP, counter);
        call_c(c, jit_count_start);
        Spot *spot = new_spot(s->name);
        int top = c->length;
        decimal(c, 0x10, 0, RSP, counter + (int)offsetof(Counter, last));
        decimal(c, 0x5C, 0, RSP, n);
        decimal(c, 0x59, 0, RSP, counter + (int)offsetof(Counter, way));
        put_byte(c, 0x66), put_byte(c, 0x0F), put_byte(c, 0xEF), put_byte(c, 0xC9);   /* xmm1 = 0 */
        put_byte(c, 0x66), put_byte(c, 0x0F), put_byte(c, 0x2E), put_byte(c, 0xC1);   /* xmm0 ? xmm1 */
        int end = jump(c, BELOW);
        set32(c, RSP, KIND(value), WHOLE);
        load64(c, RAX, RSP, n);
        store64(c, RSP, NUM(value), RAX);
        set64(c, RSP, PTR(value), 0);
        put_away(c, spot, slot + 4, 0);
        load_address(c, RCX, s);
        address(c, RDX, RSP, n);
        call_c(c, jit_looping);
        write_lines(c, &s->body, &inner, slot + 5);
        land_all(c, &inner.skips, c->length);
        decimal(c, 0x10, 0, RSP, n);
        decimal(c, 0x58, 0, RSP, counter + (int)offsetof(Counter, step));
        decimal(c, 0x11, 0, RSP, n);
        jump_back(c, top);
        land(c, end);
        land_all(c, &inner.stops, c->length);
        load_address(c, RCX, s);
        call_c(c, jit_looped);
        return;
    }
    case S_STOP:
    case S_SKIP:
        if (loop) {
            keep(s->type == S_STOP ? &loop->stops : &loop->skips, jump(c, ALWAYS));
        } else {
            number_in_eax(c, s->type == S_STOP ? STOPPED : SKIPPED);
            keep(&c->leaves, jump(c, ALWAYS));
        }
        return;
    case S_GIVE:
        value_of(c, s->a, slot);
        move(c, RCX, RSI);
        address(c, RDX, RSP, temporary(c, slot));
        call_c(c, jit_give);
        give_back(c, loop);
        return;
    default: {
        load_address(c, RCX, s);
        move(c, RDX, RBX);
        move(c, R8, RSI);
        call_c(c, jit_run);
        put_byte(c, 0x85), put_byte(c, 0xC0);              /* test eax, eax */
        int on = jump(c, SAME);                    /* ON is 0 */
        if (loop) {
            put_byte(c, 0x83), put_byte(c, 0xF8), put_byte(c, STOPPED);
            keep(&loop->stops, jump(c, SAME));
            put_byte(c, 0x83), put_byte(c, 0xF8), put_byte(c, SKIPPED);
            keep(&loop->skips, jump(c, SAME));
            give_back(c, loop);
        } else {
            keep(&c->leaves, jump(c, ALWAYS));
        }
        land(c, on);
        return;
    }
    }
}

static void write_lines(Code *c, Block *block, Loop *loop, int slot)
{
    for (int i = 0; i < block->count; i++)
        write_line(c, block->items[i], loop, slot);
}

/* ------------------------------------------------ a whole block */

typedef int (*Compiled)(Scope *scope, Value *given);

static Compiled compile(Block *block)
{
    Code c = {0};
    /* push rbp; mov rbp, rsp; push rbx; push rsi */
    put_byte(&c, 0x55);
    move(&c, RBP, RSP);
    put_byte(&c, 0x53);
    put_byte(&c, 0x56);
    move(&c, RBX, RCX);
    move(&c, RSI, RDX);
    /* Room for the temporaries, touching each page on the way down, as Windows
       needs when a frame is bigger than one page. */
    number_in_eax(&c, 0);
    int size_first = c.length - 4;
    move(&c, R10, RSP);
    int again = c.length;
    put_byte(&c, 0x3D), word32(&c, 4096);              /* cmp eax, 4096 */
    int small = jump(&c, NOT_ABOVE);
    put_byte(&c, 0x49), put_byte(&c, 0x81), put_byte(&c, 0xEA), word32(&c, 4096);  /* sub r10, 4096 */
    put_byte(&c, 0x4D), put_byte(&c, 0x85), put_byte(&c, 0x12);                    /* test [r10], r10 */
    put_byte(&c, 0x2D), word32(&c, 4096);              /* sub eax, 4096 */
    jump_back(&c, again);
    land(&c, small);
    number_in_eax(&c, 0);
    int size_second = c.length - 4;
    put_byte(&c, 0x48), put_byte(&c, 0x29), put_byte(&c, 0xC4);                    /* sub rsp, rax */

    write_lines(&c, block, NULL, 0);
    put_byte(&c, 0x31), put_byte(&c, 0xC0);                /* xor eax, eax: ON */
    land_all(&c, &c.leaves, c.length);
    put_byte(&c, 0x48), put_byte(&c, 0x8D), put_byte(&c, 0x65), put_byte(&c, 0xF0);    /* lea rsp, [rbp-16] */
    put_byte(&c, 0x5E);
    put_byte(&c, 0x5B);
    put_byte(&c, 0x5D);
    put_byte(&c, 0xC3);

    int size = 32 + 32 * c.temporaries;
    memcpy(c.bytes + size_first, &size, 4);
    memcpy(c.bytes + size_second, &size, 4);

    void *made = VirtualAlloc(NULL, (size_t)c.length, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    DWORD old;
    if (made) {
        memcpy(made, c.bytes, (size_t)c.length);
        if (!VirtualProtect(made, (size_t)c.length, PAGE_EXECUTE_READ, &old))
            made = NULL;
        else
            FlushInstructionCache(GetCurrentProcess(), made, (size_t)c.length);
    }
    free(c.bytes);
    return (Compiled)made;
}
