"""Packs machine code (a COFF object file) into a Windows .exe.

Usually a big tool called a linker does this. Plain only needs a small part of
that job, so it is done here and nothing extra has to be installed.
"""
import struct

BASE = 0x140000000  # where Windows puts the program in memory
PAGE = 0x1000
BLOCK = 0x200

# Functions that do not come from msvcrt.dll.
OTHER = {**dict.fromkeys(("SetConsoleOutputCP", "GetConsoleProcessList", "GetStdHandle",
                          "GetConsoleMode", "ReadConsoleW", "WideCharToMultiByte"),
                         "KERNEL32.dll"),
         "__chkstk": "ntdll.dll",  # makes room when a program has very many values
         # The newer library, which writes and reads decimals exactly.
         "__stdio_common_vsprintf": "ucrtbase.dll", "strtod": "ucrtbase.dll"}


def round_up(number, step):
    return (number + step - 1) // step * step


def read_object(data):
    """Return the sections and symbols of a COFF object file."""
    _, count, _, symbol_start, symbol_count, optional, _ = struct.unpack_from("<HHIIIHH", data)
    strings = symbol_start + symbol_count * 18

    sections = []
    for i in range(count):
        (name, _, _, size, start, reloc_start, _, reloc_count, _,
         flags) = struct.unpack_from("<8sIIIIIIHHI", data, 20 + optional + i * 40)
        relocations = [struct.unpack_from("<IIH", data, reloc_start + r * 10)
                       for r in range(reloc_count)]
        sections.append({
            "name": name.rstrip(b"\0").decode(),
            "code": bool(flags & 0x20),
            "data": bytearray(data[start:start + size]) if start else bytearray(size),
            "align": 1 << max(((flags >> 20) & 0xF) - 1, 0),
            "drop": bool(flags & 0xA00) or name.startswith((b".pdata", b".xdata", b".debug")),
            "relocations": relocations,
        })

    symbols = {}
    index = 0
    while index < symbol_count:
        raw, value, section, _, _, extra = struct.unpack_from("<8sIhHBB", data,
                                                              symbol_start + index * 18)
        if raw[:4] == b"\0\0\0\0":
            start = strings + struct.unpack_from("<I", raw, 4)[0]
            name = data[start:data.index(b"\0", start)].decode()
        else:
            name = raw.rstrip(b"\0").decode()
        symbols[index] = (name, value, section)
        index += 1 + extra
    return sections, symbols


def place(part, block):
    """Add a section to a block of the program and return where it starts."""
    block.extend(b"\0" * (round_up(len(block), part["align"]) - len(block)))
    start = len(block)
    block.extend(part["data"])
    return start


def import_table(names, address):
    """Build the list of Windows functions to load, placed at `address`."""
    libraries = {}
    for name in names:
        libraries.setdefault(OTHER.get(name, "msvcrt.dll"), []).append(name)

    table = bytearray(20 * (len(libraries) + 1))

    def add(data):
        table.extend(b"\0" * (round_up(len(table), 8) - len(table)))
        start = address + len(table)
        table.extend(data)
        return start

    slots = {}
    for number, (library, functions) in enumerate(libraries.items()):
        entries = [add(b"\0\0" + f.encode() + b"\0") for f in functions]
        packed = b"".join(struct.pack("<Q", e) for e in entries + [0])
        lookup, loaded = add(packed), add(packed)
        for i, function in enumerate(functions):
            slots[function] = loaded + i * 8  # Windows writes the real address here
        struct.pack_into("<IIIII", table, number * 20,
                         lookup, 0, 0, add(library.encode() + b"\0"), loaded)
    return table, slots


def link(object_file, entry):
    """Return the bytes of an .exe that starts at the function `entry`."""
    sections, symbols = read_object(object_file)
    code, data = bytearray(), bytearray()
    offsets = {}
    for number, part in enumerate(sections, 1):
        if not part["drop"]:
            offsets[number] = (part["code"], place(part, code if part["code"] else data))

    wanted = []
    for part in sections:
        if not part["drop"]:
            for _, index, _ in part["relocations"]:
                name, _, section = symbols[index]
                if section == 0 and name != "_fltused" and name not in wanted:
                    wanted.append(name)

    # One small jump per imported function, at the end of the code.
    code.extend(b"\xcc" * (round_up(len(code), 16) - len(code)))
    jumps = {}
    for name in wanted:
        jumps[name] = len(code)
        code.extend(b"\xff\x25\0\0\0\0")

    code_at = PAGE
    data_at = code_at + round_up(len(code), PAGE)
    data.extend(b"\0" * (round_up(len(data), 16) - len(data)))
    table_at = data_at + len(data)
    table, slots = import_table(wanted, table_at)
    data.extend(table)

    for name, offset in jumps.items():
        struct.pack_into("<i", code, offset + 2, slots[name] - (code_at + offset + 6))

    def address_of(index):
        name, value, section = symbols[index]
        if section == 0:
            return code_at + jumps[name]
        in_code, start = offsets[section]
        return (code_at if in_code else data_at) + start + value

    for number, part in enumerate(sections, 1):
        if part["drop"]:
            continue
        in_code, start = offsets[number]
        block, block_at = (code, code_at) if in_code else (data, data_at)
        for where, index, kind in part["relocations"]:
            spot = start + where
            target = address_of(index)
            if kind == 1:  # a full 64-bit address
                old = struct.unpack_from("<Q", block, spot)[0]
                struct.pack_into("<Q", block, spot, BASE + target + old)
            elif kind == 3:  # an address counted from the start of the program
                old = struct.unpack_from("<I", block, spot)[0]
                struct.pack_into("<I", block, spot, target + old)
            elif 4 <= kind <= 9:  # a distance from the next instruction
                old = struct.unpack_from("<i", block, spot)[0]
                after = block_at + spot + 4 + (kind - 4)
                struct.pack_into("<i", block, spot, target + old - after)
            else:
                raise ValueError(f"Unknown kind of address in the machine code: {kind}")

    start_at = next(address_of(i) for i, (name, _, section) in symbols.items()
                    if name == entry and section > 0)

    code_size, data_size = round_up(len(code), BLOCK), round_up(len(data), BLOCK)
    image_size = data_at + round_up(len(data), PAGE)

    header = bytearray(b"MZ" + b"\0" * 58 + struct.pack("<I", 64))
    header += b"PE\0\0" + struct.pack("<HHIIIHH", 0x8664, 2, 0, 0, 0, 240, 0x23)
    header += struct.pack("<HBBIIIII", 0x20B, 14, 0, code_size, data_size, 0, start_at, code_at)
    header += struct.pack("<QIIHHHHHHIIIIHHQQQQII", BASE, PAGE, BLOCK, 6, 0, 0, 0, 6, 0, 0,
                          image_size, BLOCK * 2, 0, 3, 0x100,
                          0x4000000, 0x10000, 0x100000, 0x1000, 0, 16)
    folders = [(0, 0)] * 16
    folders[1] = (table_at, len(table))
    header += b"".join(struct.pack("<II", *folder) for folder in folders)

    file_at = BLOCK * 2
    for name, block, at, size, flags in ((b".text", code, code_at, code_size, 0x60000020),
                                         (b".data", data, data_at, data_size, 0xC0000040)):
        header += struct.pack("<8sIIIIIIHHI", name, len(block), at, size, file_at,
                              0, 0, 0, 0, flags)
        file_at += size

    return bytes(header.ljust(BLOCK * 2, b"\0")
                 + code.ljust(code_size, b"\xcc") + data.ljust(data_size, b"\0"))
