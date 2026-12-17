/* payload.c — код, который патчится в хвост исполняемого сегмента ntdll.so
 * (vaddr 0x82080..0x83000, padding после .fini).
 *
 * Вызывается из перехваченного segv_handler до штатной обработки Wine.
 * Никаких вызовов Windows API из него нет: только логирование/резолв
 * TABLE1 на уже загруженную libcef.dll.
 * Успешный резолв TABLE1 (NONCANON_T1_OK) не логируется; в лог пишутся
 * только ошибки (NONCANON_T1_NOCEF/NONCANON_NTDLL) и нераспознанные SIGSEGV.
 * Логирует только SIGSEGV с si_code == SI_KERNEL и инструкцией thunk'а:
 *  - `FF 25 disp32` / `48 FF 25 disp32` — jmp qword ptr [rip+disp] (и FF 15);
 *  - `mov reg,[rip+disp32]; jmp reg` — 48 8b 05 disp32; 48 ff e0 (jmp rax),
 *    4c 8b 15 disp32; 49 ff e2 (jmp r10) и аналогичные с REX;
 * т.е. неканонические прыжки через таблицы thunk'ов. Для всех остальных
 * исключений/процессов — немедленный return, без I/O.
 *
 * Использует только raw syscalls, без libc (no relocations, no PLT).
 */
#define _GNU_SOURCE
#include <signal.h>
#include <ucontext.h>
#include <stdint.h>

#ifndef LOG_PATH
#define LOG_PATH "/tmp/rp-launcher-rage-mp-ntdll.log"
#endif

#ifndef TABLE_LOG_PATH
#define TABLE_LOG_PATH "/tmp/rp-launcher-rage-mp-ntdll-table.log"
#endif

/* Ключ Themida-таблиц: TABLE2 (EOSSDK) подтвердил raw = ENC_BASE + RVA. */
#define ENC_BASE 0xeaf1e7d08c64eae6ULL

static inline long sc1(long n, long a)
{
    long r;
    __asm__ volatile("syscall" : "=a"(r) : "a"(n), "D"(a) : "rcx", "r11", "memory");
    return r;
}
static inline long sc3(long n, long a, long b, long c)
{
    long r;
    __asm__ volatile("syscall" : "=a"(r) : "a"(n), "D"(a), "S"(b), "d"(c)
                     : "rcx", "r11", "memory");
    return r;
}
static inline long sc4(long n, long a, long b, long c, long d)
{
    long r;
    register long r10 __asm__("r10") = d;
    __asm__ volatile("syscall" : "=a"(r) : "a"(n), "D"(a), "S"(b), "d"(c), "r"(r10)
                     : "rcx", "r11", "memory");
    return r;
}

static const char HEX[] = "0123456789abcdef";

static char *a_str(char *p, char *e, const char *s)
{
    while (*s && p < e) *p++ = *s++;
    return p;
}
static char *a_hex(char *p, char *e, uint64_t v)
{
    p = a_str(p, e, "0x");
    int started = 0;
    for (int i = 60; i >= 0; i -= 4) {
        unsigned d = (unsigned)((v >> i) & 0xf);
        if (d || started || i == 0) {
            if (p < e) *p++ = HEX[d];
            started = 1;
        }
    }
    return p;
}
static void log_write(char *buf, char *p)
{
    *p++ = '\n';
    long fd = sc4(257, -100, (long)LOG_PATH, 0x80441, 0644);
    if (fd >= 0) {
        sc3(1, fd, (long)buf, (long)(p - buf));
        sc1(3, fd);
    }
}
static char *a_dec(char *p, char *e, long v)
{
    char tmp[24];
    int n = 0;
    unsigned long u;
    if (v < 0) { p = a_str(p, e, "-"); u = (unsigned long)(-v); }
    else u = (unsigned long)v;
    do { tmp[n++] = (char)('0' + (u % 10)); u /= 10; } while (u && n < 24);
    while (n && p < e) *p++ = tmp[--n];
    return p;
}

static int is_user_canonical(uint64_t a)
{
    return a >= 0x10000ULL && a < 0x0000800000000000ULL;
}

static int page_ok(uint64_t a)
{
    if (!is_user_canonical(a)) return 0;
    unsigned char vec = 0;
    return sc3(27, (long)(a & ~0xfffULL), 0x1000, (long)&vec) == 0;
}

static int has_sub(const char *s, const char *sub)
{
    for (; *s; s++) {
        const char *a = s, *b = sub;
        while (*a && *b && *a == *b) { a++; b++; }
        if (!*b) return 1;
    }
    return 0;
}

static uint64_t parse_hex(const char *s)
{
    uint64_t v = 0;
    for (; *s; s++) {
        char c = *s;
        int d;
        if (c >= '0' && c <= '9') d = c - '0';
        else if (c >= 'a' && c <= 'f') d = c - 'a' + 10;
        else if (c >= 'A' && c <= 'F') d = c - 'A' + 10;
        else break;
        v = (v << 4) | (uint64_t)d;
    }
    return v;
}

/* Найти базу модуля по подстроке пути в /proc/self/maps (first mapping). */
static uint64_t find_module_base(const char *needle)
{
    long fd = sc4(257, -100, (long)"/proc/self/maps", 0, 0);
    if (fd < 0) return 0;
    char buf[512], line[384];
    int ll = 0;
    uint64_t best = ~0ULL;
    for (;;) {
        long n = sc3(0, fd, (long)buf, sizeof(buf));
        if (n <= 0) break;
        for (long i = 0; i < n; i++) {
            char ch = buf[i];
            if (ch == '\n') {
                line[ll] = 0;
                if (has_sub(line, needle)) {
                    uint64_t a = parse_hex(line);
                    if (a && a < best) best = a;
                }
                ll = 0;
            } else if (ll < (int)sizeof(line) - 1) {
                line[ll++] = ch;
            }
        }
    }
    sc1(3, fd);
    if (best == ~0ULL) return 0;
    uint64_t cand[3] = { best, best & ~0xffffULL, best & ~0xfffULL };
    for (int i = 0; i < 3; i++) {
        uint64_t a = cand[i];
        if (a && page_ok(a) && *(volatile uint16_t *)(uintptr_t)a == 0x5a4d)
            return a;
    }
    return 0;
}

/* Разбор PE export-таблицы загруженного модуля (без libc). */
static uint64_t pe_export(uint64_t base, const char *name)
{
    if (!base || !page_ok(base)) return 0;
    if (*(volatile uint16_t *)(uintptr_t)base != 0x5a4d) return 0;
    uint32_t lfanew = *(volatile uint32_t *)(uintptr_t)(base + 0x3c);
    if (lfanew > 0x100000) return 0;
    uint64_t opt = base + lfanew + 0x18;
    if (!page_ok(opt)) return 0;
    uint32_t exp_rva = *(volatile uint32_t *)(uintptr_t)(opt + 112);
    if (!exp_rva) return 0;
    uint64_t ed = base + exp_rva;
    if (!page_ok(ed)) return 0;
    uint32_t nnames = *(volatile uint32_t *)(uintptr_t)(ed + 24);
    uint32_t funcs = *(volatile uint32_t *)(uintptr_t)(ed + 28);
    uint32_t names = *(volatile uint32_t *)(uintptr_t)(ed + 32);
    uint32_t ords = *(volatile uint32_t *)(uintptr_t)(ed + 36);
    if (nnames > 100000) return 0;
    for (uint32_t i = 0; i < nnames; i++) {
        uint64_t pn = base + *(volatile uint32_t *)(uintptr_t)(base + names + i * 4);
        const char *a = (const char *)(uintptr_t)pn;
        const char *b = name;
        while (*a && *a == *b) { a++; b++; }
        if (*a == 0 && *b == 0) {
            uint16_t ord = *(volatile uint16_t *)(uintptr_t)(base + ords + i * 2);
            uint32_t fr = *(volatile uint32_t *)(uintptr_t)(base + funcs + ord * 4);
            return base + fr;
        }
    }
    return 0;
}

/* Индекс регистра x86 (rax=0..rdi=7, r8..r15=8..15) -> glibc REG_* в gregs. */
static int x86reg_to_greg(int r)
{
    static const signed char map[16] = {
        REG_RAX, REG_RCX, REG_RDX, REG_RBX, REG_RSP, REG_RBP, REG_RSI, REG_RDI,
        REG_R8, REG_R9, REG_R10, REG_R11, REG_R12, REG_R13, REG_R14, REG_R15
    };
    return map[r & 15];
}

static void log_t1_event(const char *tag, uint64_t rip, uint64_t slot,
                         uint64_t lib, uint64_t rva, uint64_t fn)
{
    char buf[512];
    char *p = buf, *e = buf + sizeof(buf) - 2;
    p = a_str(p, e, tag);
    p = a_str(p, e, " pid=");
    p = a_dec(p, e, (long)sc1(39, 0));
    p = a_str(p, e, " tid=");
    p = a_dec(p, e, (long)sc1(186, 0));
    p = a_str(p, e, " rip=");
    p = a_hex(p, e, rip);
    p = a_str(p, e, " slot=");
    p = a_hex(p, e, slot);
    p = a_str(p, e, " libcef=");
    p = a_hex(p, e, lib);
    p = a_str(p, e, " rva=");
    p = a_hex(p, e, rva);
    p = a_str(p, e, " fn=");
    p = a_hex(p, e, fn);
    log_write(buf, p);
}

int log_segv(int sig, siginfo_t *info, ucontext_t *uc)
{
    if (!info || !uc) return 0;
    uint64_t rip = (uint64_t)uc->uc_mcontext.gregs[REG_RIP];
    if (rip < 0x10000) return 0;
    if (info->si_code != SI_KERNEL) return 0;
    const unsigned char *c = (const unsigned char *)(uintptr_t)rip;
    int pos = 0;
    if ((c[0] & 0xf0) == 0x40) pos = 1;

    uint64_t slot = 0, target = 0;
    if (c[pos] == 0xff && (c[pos + 1] == 0x25 || c[pos + 1] == 0x15)) {
        /* jmp/call qword ptr [rip+disp32] */
        int32_t disp = (int32_t)((uint32_t)c[pos + 2] |
                                 ((uint32_t)c[pos + 3] << 8) |
                                 ((uint32_t)c[pos + 4] << 16) |
                                 ((uint32_t)c[pos + 5] << 24));
        slot = rip + (uint64_t)(pos + 6) + (int64_t)disp;
        if (!is_user_canonical(slot)) return 0;
        target = *(volatile uint64_t *)(uintptr_t)slot;
    } else if (c[pos] == 0xff && (c[pos + 1] & 0xf8) == 0xe0) {
        /* mov reg,[rip+disp32]; jmp reg (48 8b 05 ..; 48 ff e0 и т.п.) */
        uint64_t rex = pos ? (uint64_t)c[0] : 0;
        int jreg = (c[pos + 1] & 7) | (int)((rex & 1) << 3);
        if (rip < 0x10000 + 7) return 0;
        const unsigned char *m = (const unsigned char *)(uintptr_t)(rip - 7);
        if ((m[0] & 0xf0) != 0x40 || m[1] != 0x8b || (m[2] & 0xc7) != 0x05)
            return 0;
        int mreg = ((m[2] >> 3) & 7) | (int)(((m[0] & 4) != 0) ? 8 : 0);
        if (mreg != jreg) return 0;
        int32_t disp = (int32_t)((uint32_t)m[3] |
                                 ((uint32_t)m[4] << 8) |
                                 ((uint32_t)m[5] << 16) |
                                 ((uint32_t)m[6] << 24));
        slot = rip + (int64_t)disp;
        if (!is_user_canonical(slot)) return 0;
        target = (uint64_t)uc->uc_mcontext.gregs[x86reg_to_greg(jreg)];
    } else {
        return 0;
    }

    /* TABLE1: raw = ENC_BASE + RVA экспорта libcef.dll.
     * Резолвим только при уже загруженной libcef.dll, без записи в TABLE1. */
    if ((target >> 32) == 0xeaf1e7d0ULL) {
        uint64_t mp = find_module_base("/multiplayer.dll");
        if (mp && slot >= mp + 0x127d030ULL && slot < mp + 0x127d400ULL) {
            uint64_t rva = target - ENC_BASE;
            uint64_t lib = find_module_base("/cef/libcef.dll");
            uint64_t fn = lib ? lib + rva : 0;
            if (lib && rva < 0x4000000ULL && is_user_canonical(fn) && page_ok(fn)) {
                uc->uc_mcontext.gregs[REG_RIP] = (greg_t)fn;
                /* Успешные резолвы не логируем: в долгой игре каждый CEF-вызов
                 * открывал бы noncanon-ntdll.log и съедал диск/FPS. */
                return 1;
            }
            log_t1_event("NONCANON_T1_NOCEF", rip, slot, lib, rva, fn);
            return 0;
        }
    }

    char buf[512];
    char *p = buf, *e = buf + sizeof(buf) - 2;
    p = a_str(p, e, "NONCANON_NTDLL pid=");
    p = a_dec(p, e, (long)sc1(39, 0));
    p = a_str(p, e, " rip=");
    p = a_hex(p, e, rip);
    p = a_str(p, e, " slot=");
    p = a_hex(p, e, slot);
    p = a_str(p, e, " target=");
    p = a_hex(p, e, target);
    p = a_str(p, e, " rax=");
    p = a_hex(p, e, (uint64_t)uc->uc_mcontext.gregs[REG_RAX]);
    p = a_str(p, e, " rcx=");
    p = a_hex(p, e, (uint64_t)uc->uc_mcontext.gregs[REG_RCX]);
    p = a_str(p, e, " rdx=");
    p = a_hex(p, e, (uint64_t)uc->uc_mcontext.gregs[REG_RDX]);
    log_write(buf, p);
    return 0;
}
