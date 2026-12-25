// Аквариум: мир самокопирующихся программ по мотивам Tierra (Томас Рэй, 1991).
//
// Команды выдуманы и живут только в массиве soup. Настоящий процессор их не исполняет: функция exec() читает число от 0 до 31
// и меняет поля структуры. Все адреса берутся по модулю N, поэтому выйти за пределы мира программе нечем.
//
// Мир одномерный, 262 144 ячейки. Страница сворачивает его кривой Гильберта в квадрат 512x512: соседи по памяти остаются соседями на поле.
// Вся структура W без указателей, сохранение это запись её на диск целиком.
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define SIDE 512
#define N (SIDE * SIDE)
#define MAXC 16384     // мест для организмов, номер 0 занят под «пусто»
#define MAXG 32768     // мест для геномов
#define MAXS 8192      // мест для видов
#define MAXLEN 240     // самая длинная программа
#define MINLEN 12
#define STACK 10
#define NEAR 1200      // где ищут место для потомка и кого при этом вытесняют
#define LOOK 1500      // как далеко команда перехода ищет метку
#define VERSION 5

enum { NOP0, NOP1, OR1, SHL, ZERO, IFZ, SUBCAB, SUBAAC, INCA, INCB, DECC, INCC, PUSHA, PUSHB, PUSHC, PUSHD, POPA, POPB, POPC, POPD,
       JMP, JMPB, CALL, RET, MOVCD, MOVAB, MOVII, ADR, ADRB, ADRF, MAL, DIVIDE };

typedef struct {
  int32_t start, size, dstart, dsize, ip, r[4], st[STACK], sp;
  uint32_t uid, born, errors, births, wrote, own, alien, kin, stolen; // own/alien/kin: чьим кодом скопированы ячейки, stolen: чужой геном в потомке
  uint16_t geno, thief, host;                                      // thief: чей геном копируют, host: чей код исполняли последним
} Creature;

typedef struct { uint64_t hash; uint32_t alive; uint16_t species, len; uint8_t code[MAXLEN]; } Genome;

typedef struct {
  uint32_t id, parent, genus, alive, peak, births, kids, gen;      // id растёт и не повторяется, parent это id, gen: сколько видов в роду
  float hue;                                                       // цвет 0..1 передаётся по наследству с небольшим сдвигом
  double born, died, own, alien, kin, taken;                       // возраст мира в командах; счётчики с забыванием
  uint16_t len, used; uint8_t code[MAXLEN];
} Species;

typedef struct {
  uint32_t version, bytes;
  uint64_t rng;
  double age;                                                      // сколько команд исполнено
  uint32_t round, cursor, next_uid, next_species, alive, copies, births, deaths, stolen, seeded, woken, nfree;
  int32_t lagoon; uint32_t lagoon_until;                           // какая четверть поля сейчас отгорожена
  float dry_x, dry_y, dry_r; uint32_t dry_until, winter;           // засуха: место, радиус, до какого круга; зима: 0 или 1
  uint8_t soup[N];
  uint16_t owner[N];
  uint16_t freec[MAXC];
  Creature c[MAXC];
  Genome g[MAXG];
  Species s[MAXS];
} World;

// Части тела. Ген это пара команд: pushd и любая следующая, её младшие три бита называют часть. Две одинаковые пары: часть крупнее.
// Гены появляются и теряются от обычных ошибок копирования, поэтому хищники заводятся сами. За каждую часть платят ходами.
enum { JAW, SHELL, SPIKE, LOCK, LEAF, SAIL, HERD, HEART, PARTS };
typedef struct { uint32_t n, hunter, prey; int32_t won; } Bite;     // won: 1 съел, 0 не вышло, -1 погиб сам

// То, что живёт рядом с миром и на диск не пишется: части тел выводятся из кода, сытость после перезапуска начинается с нуля.
typedef struct {
  uint8_t part[MAXG][PARTS];
  uint32_t food[MAXC];                                             // запас ходов от съеденного
  uint16_t kills[MAXC];
  uint8_t loot[MAXC];                                             // часть тела, отнятая у добычи: достанется следующему потомку
  float ice, flood; uint32_t split, burst, freaks;                 // большие события: сколько планеты подо льдом, уровень воды, раскол, до какого круга гамма-вспышка; freaks: сколько было крупных мутаций
  uint32_t hero, beast, law, bites, still;                         // hero: глава рода, за которым следят; beast: чудовище; law: временный закон; still: копирование без ошибок, для пробы
  Bite bite[64];
  float price[PARTS];                                              // сколько ходов стоит часть сейчас
} Extra;
enum { NOLAW, STORM, NIGHT, SMALL, PEACE };                        // буря мутаций, вечная ночь, большим быть дорого, перемирие
#define X(w) ((Extra *)((w) + 1))
#define GEAR(w, id) (X(w)->part[(w)->c[id].geno])

static void parts_of(const uint8_t *code, int len, uint8_t *out) {
  memset(out, 0, PARTS);
  for (int i = 0; i + 1 < len; i++) if (code[i] == PUSHD) { uint8_t *p = &out[code[++i] & 7]; if (*p < 3) ++*p; }
}

#define QUARTER (N / 4)
#define LAGOON 20000    // сколько кругов живёт лагуна
static inline int pool(int a) { return a / QUARTER; }
// Стена между местами: лагуна отгорожена всегда, а расколотая планета это четыре отдельных мира.
static inline int walled(const World *w, int a, int b) { return X(w)->split ? pool(a) != pool(b) : (pool(a) == w->lagoon) != (pool(b) == w->lagoon); }

static uint16_t hx[N], hy[N];                                      // номер ячейки -> место на поле
static float lat[N], high[N];                                      // то же место на шаре: широта от 0 до 1 и высота над морем

// Рельеф: тот же целочисленный шум, что рисует planet.js, иначе потоп затопил бы не те берега.
static float corner(int i, int j, int k, float x, float y, float z) {
  uint32_t h = (uint32_t)i * 374761393u + (uint32_t)j * 668265263u + (uint32_t)k * 1103515245u; h = (h ^ h >> 13) * 1274126177u; int g = (h ^ h >> 16) & 15;
  float u = g < 8 ? x : y, v = g < 4 ? y : g == 12 || g == 14 ? x : z; return (g & 1 ? -u : u) + (g & 2 ? -v : v);
}
static float noise(float x, float y, float z) {
  int i = floorf(x), j = floorf(y), k = floorf(z); x -= i; y -= j; z -= k; float o[4], a = x * x * x * (x * (x * 6 - 15) + 10), b = y * y * y * (y * (y * 6 - 15) + 10), c = z * z * z * (z * (z * 6 - 15) + 10);
  for (int q = 0; q < 4; q++) { int e = q & 1, f = q >> 1; float l = corner(i, j + e, k + f, x, y - e, z - f), r = corner(i + 1, j + e, k + f, x - 1, y - e, z - f); o[q] = l + (r - l) * a; }
  float l = o[0] + (o[1] - o[0]) * b, r = o[2] + (o[3] - o[2]) * b; return l + (r - l) * c;
}
static void globe(int a) {
  float u = (hx[a] + .5f) / SIDE * 2 - 1, v = (hy[a] + .5f) / SIDE * 2 - 1, d = 1 - fabsf(u) - fabsf(v), r = 1 - fabsf(d), t = r > 0 ? ((fabsf(v) - fabsf(u)) / r + 1) * 0.785398f : 0, f = r * sqrtf(fmaxf(0, 2 - r * r));
  float x = f * cosf(t) * (u < 0 ? -1 : 1), y = (1 - r * r) * (d < 0 ? -1 : 1), z = f * sinf(t) * (v < 0 ? -1 : 1), w[3]; static const float O[3] = {11, 23, 37};
  for (int k = 0; k < 3; k++) w[k] = noise(x * 1.7f + O[k], y * 1.7f + O[k], z * 1.7f + O[k]) * .45f;
  float p = x * 1.35f + w[0], q = y * 1.35f + w[1], s = z * 1.35f + w[2]; lat[a] = fabsf(y);
  high[a] = noise(p, q, s) + .5f * noise(p * 2.03f + 5, q * 2.03f + 5, s * 2.03f + 5) + .25f * noise(p * 4.1f + 9, q * 4.1f + 9, s * 4.1f + 9) + .02f;
}

static void hilbert(void) {
  if (hx[N - 1] || hy[N - 1]) return;
  for (int d = 0; d < N; d++) {
    int x = 0, y = 0, t = d;
    for (int s = 1; s < SIDE; s *= 2) {
      int rx = 1 & (t / 2), ry = 1 & (t ^ rx);
      if (!ry) { if (rx) { x = s - 1 - x; y = s - 1 - y; } int q = x; x = y; y = q; }
      x += s * rx; y += s * ry; t /= 4;
    }
    hx[d] = x; hy[d] = y; globe(d);
  }
}

static inline uint32_t rnd(World *w) {
  w->rng ^= w->rng << 13; w->rng ^= w->rng >> 7; w->rng ^= w->rng << 17;
  return w->rng >> 32;
}
static inline uint32_t below(World *w, uint32_t n) { return (uint64_t)rnd(w) * n >> 32; }
static inline int wrap(int a) { return a & (N - 1); }
static inline int inside(int a, int start, int size) { return a >= start && a < start + size; }

// ---------- виды и геномы ----------
static uint64_t hash(const uint8_t *p, int n) {
  uint64_t h = 1469598103934665603ull;
  for (int i = 0; i < n; i++) h = (h ^ p[i]) * 1099511628211ull;
  return h ? h : 1;
}

static Species *species_by_id(World *w, uint32_t id) {
  for (int i = 1; i < MAXS && id; i++) if (w->s[i].used && w->s[i].id == id) return &w->s[i];
  return 0;
}

// Вымерший вид забывается, если он был редким и от него никто не произошёл. Заметные виды остаются в родословной.
static void prune(World *w, Species *s) {
  while (s && !s->alive && !s->kids && s->peak < 40) {
    s->used = 0;
    s = species_by_id(w, s->parent);
    if (s) s->kids--;
  }
}

static int new_species(World *w, Species *parent, const uint8_t *code, int len) {
  int k = 0;
  for (int i = 1; i < MAXS; i++) if (!w->s[i].used) { k = i; break; }
  if (!k) {                                                        // места нет: забываем самый малочисленный из вымерших без потомков
    for (int i = 1; i < MAXS; i++) if (!w->s[i].alive && !w->s[i].kids && &w->s[i] != parent && (!k || w->s[i].peak < w->s[k].peak)) k = i;
    if (!k) return 0;
    Species *p = species_by_id(w, w->s[k].parent);
    if (p) p->kids--;
  }
  Species *s = &w->s[k];
  memset(s, 0, sizeof *s);
  s->used = 1; s->id = ++w->next_species; s->born = w->age; s->len = len;
  memcpy(s->code, code, len);
  s->genus = s->id; s->hue = below(w, 1024) / 1024.f;
  if (parent) {
    s->parent = parent->id; s->gen = parent->gen + 1; parent->kids++;
    s->hue = parent->hue + ((int)below(w, 1024) + (int)below(w, 1024) - 1023) / 1024.f * 0.14f;
    s->hue -= floorf(s->hue);
    if (abs(len - parent->len) * 5 < parent->len) s->genus = parent->genus;   // тело сменилось на пятую часть и больше: новый род
  }
  return k;
}

static int genome_of(World *w, int start, int len, int parent) {
  const uint8_t *p = w->soup + start;
  uint64_t h = hash(p, len);
  int i = h % (MAXG - 1) + 1, spot = 0;
  for (int n = 0; n < 64; n++, i = i % (MAXG - 1) + 1) {           // удалённые места не рвут цепочку: смотрим все 64
    if (w->g[i].alive && w->g[i].hash == h && w->g[i].len == len && !memcmp(w->g[i].code, p, len)) return i;
    if (!w->g[i].alive && !spot) spot = i;
  }
  if (!spot) return 0;
  // Новый вид: другая длина или больше восьмой части команд отличается от первого представителя вида.
  int sp = parent ? w->g[parent].species : 0, diff = 0;
  if (sp && w->s[sp].len == len) for (int k = 0; k < len; k++) diff += w->s[sp].code[k] != p[k];
  else diff = len;
  if (diff > len / 8 && !(sp = new_species(w, sp ? &w->s[sp] : 0, p, len))) return 0;
  Genome *g = &w->g[spot];
  g->hash = h; g->alive = 0; g->species = sp; g->len = len;
  memcpy(g->code, p, len);
  parts_of(p, len, X(w)->part[spot]);
  return spot;
}

// ---------- климат ----------
// Климат решает, какая длина выгодна. У каждого места поля своя лучшая длина, от 20 до 170 команд, и эти пятна медленно ползут.
// Там, где выгодно быть очень коротким, свой копировщик уже не помещается, и прожить можно только чужим. Отсюда вечные очаги паразитов.
static float best_length(const World *w, int a) {
  float x = hx[a] / (float)SIDE, y = hy[a] / (float)SIDE, t = w->round * 3e-6f;
  float v = sinf(6.28f * (x + 0.3f * sinf(t * 3.1f)) + t * 5) + sinf(6.28f * (y * 1.3f - x * 0.6f) - t * 4) + sinf(9.4f * y + 3 * sinf(6.28f * x) + t * 3);
  return 4.2f + 0.45f * v + 0.4f * sinf(w->round * 6e-5f) - (X(w)->law == SMALL ? 0.7f : 0);   // логарифм длины; синус это эпохи: то выгодны великаны, то карлики
}

// Свет и глубина, от -1 до 1, тоже ползут по планете. Лист кормит на свету и мешает в тени. Сердце продлевает жизнь на глубине,
// а на мелководье сокращает. Поэтому ни одна часть тела не хороша везде.
static float light(const World *w, int a) {
  if (X(w)->law == NIGHT) return -1;
  float x = hx[a] / (float)SIDE, y = hy[a] / (float)SIDE, t = w->round * 4e-6f;
  return sinf(6.28f * (y + 0.25f * sinf(6.28f * x + t * 3)) - t * 6);
}
static float depth(const World *w, int a) {
  float x = hx[a] / (float)SIDE, y = hy[a] / (float)SIDE, t = w->round * 4e-6f;
  return sinf(9.4f * (x - 0.3f * y) + t * 5 + 2 * sinf(6.28f * y - t));
}

// ---------- рождение и смерть ----------
static void fill(World *w, int start, int size, int id) { for (int i = 0; i < size; i++) w->owner[start + i] = id; }

static int birth(World *w, int start, int size, int parent_geno) {
  if (!w->nfree) return 0;
  int g = genome_of(w, start, size, parent_geno);
  if (!g) return 0;
  int id = w->freec[--w->nfree];
  Creature *c = &w->c[id];
  memset(c, 0, sizeof *c);
  c->start = c->ip = start; c->size = size; c->uid = ++w->next_uid; c->born = w->round; c->geno = g;
  X(w)->food[id] = X(w)->kills[id] = X(w)->loot[id] = 0;
  fill(w, start, size, id);
  Species *s = &w->s[w->g[g].species];
  w->g[g].alive++; s->births++; w->births++; w->alive++;
  if (++s->alive > s->peak) s->peak = s->alive;
  return id;
}

static void kill(World *w, int id) {
  Creature *c = &w->c[id];
  Species *s = &w->s[w->g[c->geno].species];
  fill(w, c->start, c->size, 0);                                   // код остаётся лежать в памяти, как раковина
  if (c->dsize) fill(w, c->dstart, c->dsize, 0);
  w->g[c->geno].alive--; w->alive--; w->deaths++;
  c->size = 0; w->freec[w->nfree++] = id;
  if (!--s->alive) { s->died = w->age; prune(w, s); }
}

static void block(World *w, int a, int *start, int *size) {
  Creature *c = &w->c[w->owner[a]];
  if (inside(a, c->start, c->size)) { *start = c->start; *size = c->size; } else { *start = c->dstart; *size = c->dsize; }
}

// Место для потомка: ближайшая дыра. Нет дыры: умирает самый старый сосед, ошибки старят быстрее.
static int room(World *w, int self, int size) {
  int at = w->c[self].start, l0 = w->lagoon * QUARTER, l1 = l0 + QUARTER, in = pool(at) == w->lagoon;
  if (below(w, 40) < 1u + 4 * GEAR(w, self)[SAIL]) {                                          // изредка потомка уносит далеко, но не через стену лагуны
    int far = in ? l0 + (int)below(w, QUARTER) : (int)below(w, N);
    if (!walled(w, far, at)) at = far;
  }
  int lo = at - NEAR < 0 ? 0 : at - NEAR, hi = at + NEAR > N ? N : at + NEAR;
  if (X(w)->split) { l0 = pool(at) * QUARTER; l1 = l0 + QUARTER; in = 1; }
  if (in) { if (lo < l0) lo = l0; if (hi > l1) hi = l1; }
  else if (at < l0) { if (hi > l0) hi = l0; }
  else if (lo < l1) lo = l1;
  for (int tries = 0; tries < 40; tries++) {
    int best = -1, dist = 1 << 30, old = 0; float worst = -1;
    for (int a = lo; a < hi;) {
      if (w->owner[a]) {
        int s, z; block(w, a, &s, &z);
        int id = w->owner[a]; Creature *c = &w->c[id];
        float v = (float)(w->round - c->born) * (1 + c->errors * 0.02f / (1 + c->births))
                * (1 + 1.5f * w->s[w->g[c->geno].species].alive / w->alive) * (GEAR(w, id)[HEART] ? expf(-0.3f * GEAR(w, id)[HEART] * depth(w, c->start)) : 1);   // болезни бьют по самым многочисленным
        if (id != self && c->uid != X(w)->hero && c->uid != X(w)->beast && v > worst) { worst = v; old = id; }
        a = s + z;
      } else {
        int b = a;
        while (b < hi && !w->owner[b]) b++;
        if (b - a >= size) {
          int p = at <= a ? a : at >= b - size ? b - size : at, d = abs(p - at);
          if (d < dist) { dist = d; best = p; }
        }
        a = b;
      }
    }
    if (best >= 0) return best;
    if (!old) return -1;
    kill(w, old);
  }
  return -1;
}

// ---------- команды ----------
static inline int push(Creature *c, int v) { c->sp = (c->sp + 1) % STACK; c->st[c->sp] = v; return 1; }
static inline int pop(Creature *c) { int v = c->st[c->sp]; c->sp = (c->sp + STACK - 1) % STACK; return v; }

// Метка: ряд nop0/nop1 после команды. Ищем ближайший ряд, где всё наоборот. dir: 1 вперёд, -1 назад, 0 в обе стороны.
static int find(World *w, int ip, int dir, int *len) {
  uint8_t t[10]; int n = 0;
  while (n < 10 && w->soup[wrap(ip + 1 + n)] <= NOP1) { t[n] = !w->soup[wrap(ip + 1 + n)]; n++; }
  *len = n;
  if (!n) return -1;
  for (int d = 1; d < LOOK; d++) for (int k = 0; k < 2; k++) {
    if (dir && (k == 0) != (dir == 1)) continue;
    int a = k ? ip - d - n + 1 : ip + n + d, i = 0;
    while (i < n && w->soup[wrap(a + i)] == t[i]) i++;
    if (i == n) return wrap(a + n);
  }
  return -1;
}

// Слежка за одной программой: какие команды она исполнила и в чьём теле они лежат. В мир не входит и на него не влияет.
typedef struct { uint32_t owner; int32_t off; } Step;              // owner: uid того, чья команда, 0 если ничья; off: номер команды в его теле
static struct { uint32_t uid, n; Step s[4096]; } eye;

static void look(const World *w, int ip) {
  int h = w->owner[ip]; const Creature *o = &w->c[h];
  if (eye.n >= 4096) return;
  int own = h && inside(ip, o->start, o->size);
  eye.s[eye.n++] = (Step){ own ? o->uid : 0, own ? ip - o->start : w->soup[ip] };
}

// Крупная мутация. Обычная ошибка меняет одну команду, а здесь кусок кода удваивается, пропадает, переезжает, приходит от соседа или
// вставляется ген части тела, отнятой у добычи. Большинство таких детей не выживает, зато изредка получается новый зверь.
static int freak(World *w, int id, const uint8_t *from, int len, uint8_t *to) {
  Extra *x = X(w);
  int odds_ = x->loot[id] ? 3 : w->round < x->burst ? 4 : x->law == STORM ? 25 : 220;
  if (x->still || below(w, odds_)) return 0;
  int kind = x->loot[id] ? 5 : below(w, 5), at = below(w, 2) ? len - 1 : (int)below(w, len), n = 6 + below(w, len / 2), a, out = 0;
  uint8_t piece[MAXLEN]; 
  if (kind == 3) {                                                 // кусок соседа, живого или мёртвого
    a = w->c[id].start + (int)below(w, 1200) - 600; if (a < 0 || a + n > N) return 0;
    memcpy(piece, w->soup + a, n);
  } else if (kind > 3) { n = 2; piece[0] = PUSHD; piece[1] = 8 + (kind == 5 ? x->loot[id] - 1 : (int)below(w, 8)); x->loot[id] = 0; }
  else { if (n > len - 2) n = len - 2; a = below(w, len - n); memcpy(piece, from + a, n); if (!kind) at = a + n; }
  if (kind == 1 || kind == 2) {                                    // вырезать, а во втором случае вставить в другое место
    if (n > len / 4) n = len / 4;
    uint8_t rest[MAXLEN]; memcpy(rest, from, a); memcpy(rest + a, from + a + n, len - a - n); len -= n;
    if (kind == 1) { if (len < MINLEN) return 0; memcpy(to, rest, len); x->freaks++; return len; }
    at %= len; memcpy(to, rest, at); memcpy(to + at, piece, n); memcpy(to + at + n, rest + at, len - at); x->freaks++; return len + n;
  }
  if (len + n > MAXLEN) return 0;
  memcpy(to, from, at); out = at; memcpy(to + out, piece, n); out += n; memcpy(to + out, from + at, len - at); x->freaks++;
  return len + n;
}

static void slice(World *w, int id, int n) {
  Creature *c = &w->c[id];
  int32_t *r = c->r;
  const int seen = !X(w)->still && eye.uid && c->uid == eye.uid;
  while (n-- > 0) {
    int ip = c->ip, op = w->soup[ip], next = ip + 1, len, a, ok = 1;
    if (walled(w, ip, c->start)) { c->ip = c->start; c->errors++; continue; }   // стена лагуны непрозрачна
    if (seen) look(w, ip);
    int home = w->owner[ip];
    if (home != id && home) {
      if (GEAR(w, home)[LOCK] && w->c[home].geno != c->geno && w->g[w->c[home].geno].species != w->g[c->geno].species) { c->ip = c->start; c->errors++; continue; }   // чужое тело на замке
      c->host = home;
    }
    switch (op) {
    case OR1: r[2] ^= 1; break;
    case SHL: r[2] = (int32_t)((uint32_t)r[2] << 1); break;
    case ZERO: r[2] = 0; break;
    case IFZ: if (r[2]) next++; break;
    case SUBCAB: r[2] = wrap((uint32_t)r[0] - (uint32_t)r[1]); break;
    case SUBAAC: r[0] = wrap((uint32_t)r[0] - (uint32_t)r[2]); break;
    case INCA: r[0] = wrap((uint32_t)r[0] + 1); break;
    case INCB: r[1] = wrap((uint32_t)r[1] + 1); break;
    case DECC: r[2] = (int32_t)((uint32_t)r[2] - 1); break;
    case INCC: r[2] = (int32_t)((uint32_t)r[2] + 1); break;
    case PUSHA: case PUSHB: case PUSHC: case PUSHD: push(c, r[op - PUSHA]); break;
    case POPA: case POPB: case POPC: case POPD: r[op - POPA] = pop(c); break;
    case JMP: case JMPB: case CALL:
      a = find(w, ip, op == JMPB ? -1 : 0, &len);
      if (op == CALL) push(c, wrap(ip + 1 + len));
      if (!len) { if (op != CALL) next = r[0]; } else if (a >= 0) next = a; else { next = ip + 1 + len; ok = 0; }
      break;
    case RET: next = pop(c); break;
    case MOVCD: r[3] = r[2]; break;
    case MOVAB: r[1] = r[0]; break;
    case MOVII: {
      int to = wrap(r[0]), from = wrap(r[1]), src = w->owner[from];
      if (!inside(to, c->start, c->size) && !(c->dsize && inside(to, c->dstart, c->dsize))) { ok = 0; break; }
      if (walled(w, from, c->start)) { ok = 0; break; }
      uint8_t v = w->soup[from];
      if (!below(w, X(w)->law == STORM ? 250 : 1600) && !X(w)->still) v = below(w, 32);                       // ошибка копирования
      w->soup[to] = v; w->copies++;
      if (c->dsize && inside(to, c->dstart, c->dsize)) {
        c->wrote++;
        if (home == id) c->own++;
        else if (home && w->g[w->c[home].geno].species == w->g[c->geno].species) c->kin++;
        else c->alien++;                                           // чужой код, живой или мёртвый
        if (src && src != id && w->g[w->c[src].geno].species != w->g[c->geno].species) { c->stolen++; c->thief = w->g[w->c[src].geno].species; }
      }
      break; }
    case ADR: case ADRB: case ADRF:
      a = find(w, ip, op == ADR ? 0 : op == ADRF ? 1 : -1, &len);
      if (a >= 0) { r[0] = a; r[2] = len; } else ok = 0;
      next = ip + 1 + len;
      break;
    case MAL:
      if (c->dsize) { fill(w, c->dstart, c->dsize, 0); c->dsize = 0; }
      c->wrote = c->own = c->alien = c->kin = c->stolen = 0;
      if (r[2] < MINLEN || r[2] > MAXLEN || r[2] > c->size * 3) { ok = 0; break; }
      if ((a = room(w, id, r[2])) < 0) { ok = 0; break; }
      c->dstart = a; c->dsize = r[2]; r[0] = a;
      fill(w, a, r[2], id);
      break;
    case DIVIDE:
      if (!c->dsize || c->wrote * 10 < (uint32_t)c->dsize * 7) { ok = 0; break; }
      a = c->dsize; c->dsize = 0;
      { int taken = c->stolen * 2 > (uint32_t)a, sp = c->thief;
        fill(w, c->dstart, a, 0);
        // У украденных родов родитель тот, чей геном скопирован, а не тот, кто потратил время.
        int from = c->geno;
        for (int k = 1; taken && k < MAXC; k++) if (w->c[k].size && w->g[w->c[k].geno].species == sp) { from = w->c[k].geno; break; }
        uint8_t odd[MAXLEN]; int size = freak(w, id, w->soup + c->dstart, a, odd), at = size ? room(w, id, size) : -1;
        if (at >= 0) { memcpy(w->soup + at, odd, size); if (!birth(w, at, size, from)) { ok = 0; break; } }
        else if (!birth(w, c->dstart, a, from)) { ok = 0; break; }
        c->births++;
        if (taken) { w->s[sp].taken++; w->stolen++; }
        else { Species *me = &w->s[w->g[c->geno].species]; me->own += c->own; me->alien += c->alien; me->kin += c->kin;
          if (me->own + me->alien + me->kin > 40000) { me->own /= 2; me->alien /= 2; me->kin /= 2; me->taken /= 2; } } }
      c->wrote = c->own = c->alien = c->kin = c->stolen = 0;
      break;
    }
    c->errors += !ok;
    c->ip = wrap(next);
  }
}

// ---------- время, бедствия ----------
static int dry(const World *w, int a) {
  if (w->round >= w->dry_until) return 0;
  float x = hx[a] - w->dry_x, y = hy[a] - w->dry_y;
  return x * x + y * y < w->dry_r * w->dry_r;
}

// Цена части растёт с её распространённостью: редкая почти бесплатна, а то, что отрастили все, обходится дорого.
// Без этого хищники либо вымирали, либо съедали мир, а остальные части держались у единиц.
static void prices(World *w) {
  static const float BASE[PARTS] = { 0.17f, 0.05f, 0.03f, 0.10f, 0.03f, 0.03f, 0.04f, 0.03f };
  uint32_t n[PARTS] = {0};
  for (int i = 1; i < MAXC; i++) if (w->c[i].size) for (int q = 0; q < PARTS; q++) n[q] += GEAR(w, i)[q] > 0;
  for (int q = 0; q < PARTS; q++) X(w)->price[q] = BASE[q] * (6.0f * n[q] / (w->alive + 1) - 0.1f);
}

// ---------- охота ----------
static int kin_near(const World *w, int id) {                       // сколько родни рядом, до шести
  const Creature *c = &w->c[id];
  int n = 0, sp = w->g[c->geno].species, last = id;
  for (int a = c->start - 400 < 0 ? 0 : c->start - 400; a < c->start + 400 && a < N && n < 6; a += 8) {
    int o = w->owner[a];
    if (o && o != last && o != id && w->g[w->c[o].geno].species == sp) n++;
    if (o) last = o;
  }
  return n;
}

// Шанс съесть. Помогают челюсти и рост, мешают панцирь и стая. Без челюстей тоже можно, но хуже.
static float odds(const World *w, int hunter, int prey) {
  const uint8_t *a = GEAR(w, hunter), *b = GEAR(w, prey);
  float bite = 0.7f + 0.9f * a[JAW], hide = sqrtf(w->c[prey].size / (float)w->c[hunter].size) * (1 + 1.1f * b[SHELL] + 0.25f * b[JAW]) + 0.2f * b[HERD] * (b[HERD] ? kin_near(w, prey) : 0);
  float p = bite / (bite + hide);
  return p < 0.04f ? 0.04f : p > 0.95f ? 0.95f : p;
}

static int bite(World *w, int hunter, int prey) {
  Extra *x = X(w);
  Bite b = { ++x->bites, w->c[hunter].uid, w->c[prey].uid, 0 };
  if (below(w, 1000) < 1000 * odds(w, hunter, prey)) {
    b.won = 1; x->food[hunter] += w->c[prey].size * 5; x->kills[hunter]++;
    const uint8_t *has = GEAR(w, prey); int q = below(w, PARTS); if (has[q] && GEAR(w, hunter)[q] < 3) x->loot[hunter] = q + 1;   // отнял часть тела
    kill(w, prey);
  } else if (below(w, 100) < 22u * GEAR(w, prey)[SPIKE]) { b.won = -1; if (b.hunter != x->beast) kill(w, hunter); }   // чудовище от шипов только ранено
  x->bite[b.n % 64] = b;
  return b.won;
}

// Дикий хищник изредка бросается на кого-то рядом. Свой род не трогает.
static void hunt(World *w, int id) {
  const Creature *c = &w->c[id];
  for (int t = 0; t < 6; t++) {
    int a = c->start - 300 + (int)below(w, 600 + c->size), o;
    if (a < 0 || a >= N || !(o = w->owner[a]) || o == id || (w->c[o].uid == X(w)->hero && below(w, 3)) || w->c[o].uid == X(w)->beast || pool(a) != pool(c->start)) continue;
    if (w->c[o].size * 5 < c->size * 3) continue;                  // мелочь не стоит броска, поэтому паразитам хищник не страшен
    if (w->s[w->g[w->c[o].geno].species].genus == w->s[w->g[c->geno].species].genus) continue;
    bite(w, id, o);
    return;
  }
}

static const uint8_t ANCESTOR[] = {
  1,1,1,1, ZERO,OR1,SHL,SHL,MOVCD, ADRB,0,0,0,0, SUBAAC,MOVAB, ADRF,0,0,0,1, INCA,SUBCAB,           // измерить себя
  1,1,0,1, MAL, CALL,0,0,1,1, DIVIDE, JMP,0,0,1,0, IFZ,                                            // выделить место, скопировать, отпустить
  1,1,0,0, PUSHA,PUSHB,PUSHC, 1,0,1,0, MOVII,DECC,IFZ, JMP,0,1,0,0, INCA,INCB, JMP,0,1,0,1, IFZ,   // цикл копирования
  1,0,1,1, POPC,POPB,POPA,RET, 1,1,1,0, IFZ };

int aq_place(World *w, const uint8_t *code, int len, int at) {
  at = wrap(at); if (at + len > N) at = N - len;
  for (int i = 0; i < len; i++) if (w->owner[at + i]) kill(w, w->owner[at + i]);
  for (int i = 0; i < len; i++) w->soup[at + i] = code[i] & 31;
  return birth(w, at, len, 0);
}

// Выпустить свою программу: новый вид без предков, несколько копий рядом с местом на поле. Возвращает id вида,
// 0: нет места, -1: точно такая программа уже живёт, и потомков было бы не отличить.
int aq_release(World *w, const uint8_t *code, int len, float x, float y, int copies) {
  if (len < MINLEN || len > MAXLEN) return 0;
  uint8_t body[MAXLEN];
  for (int i = 0; i < len; i++) body[i] = code[i] & 31;
  uint64_t h = hash(body, len);
  int g = 0, at = 0; float best = 1e9f;
  for (int i = 1; i < MAXG; i++) {
    if (!w->g[i].alive) { if (!g) g = i; }
    else if (w->g[i].len == len && w->g[i].hash == h && !memcmp(w->g[i].code, body, len)) return -1;
  }
  for (int a = 0; a < N; a++) { float dx = hx[a] - x, dy = hy[a] - y, d = dx * dx + dy * dy; if (d < best) { best = d; at = a; } }
  int slot = g ? new_species(w, 0, body, len) : 0;
  if (!slot) return 0;
  uint32_t id = w->s[slot].id;
  int l0 = pool(at) * QUARTER, born = 0;
  if (at + copies * len > l0 + QUARTER) at = l0 + QUARTER - copies * len;
  for (int k = 0; k < copies; k++, at += len) {
    for (int i = 0; i < len; i++) if (w->owner[at + i]) kill(w, w->owner[at + i]);
    if (!w->s[slot].used || w->s[slot].id != id) break;
    memcpy(w->soup + at, body, len);
    if (!born) { w->g[g].species = slot; w->g[g].len = len; w->g[g].hash = 0; }
    born += birth(w, at, len, g) > 0;
  }
  if (!born) { w->s[slot].used = 0; return 0; }
  return id;
}

// Споры: время от времени просыпается вымерший вид из летописи. Чаще всего он тут же гибнет.
// Паразиту нужны хозяева без защиты, такие есть только в лагуне, туда его и заносит. Остальных выносит в море.
static void wake(World *w) {
  for (int tries = 0; tries < 200; tries++) {
    Species *s = &w->s[1 + below(w, MAXS - 1)];
    if (!s->used || s->alive || s->peak < 40) continue;
    int g = 0, slot = s - w->s, len = s->len, pest = s->alien > s->own + s->kin && w->lagoon >= 0;
    int at = pest ? w->lagoon * QUARTER + (int)below(w, QUARTER - MAXLEN) : (int)below(w, N - MAXLEN);
    if (!pest && (pool(at) == w->lagoon || pool(at + len) == w->lagoon)) return;
    for (int i = 0; i < len; i++) if (w->owner[at + i]) kill(w, w->owner[at + i]);
    for (int i = 1; i < MAXG && !g; i++) if (!w->g[i].alive) g = i;
    if (!s->used || !g) return;
    memcpy(w->soup + at, s->code, len);
    w->g[g].species = slot; w->g[g].len = len; w->g[g].hash = 0;   // место занято на миг, чтобы потомок нашёл свой вид
    if (birth(w, at, len, g)) w->woken++;
    return;
  }
}

static void seed(World *w) {
  for (int i = 0; i < 9; i++) aq_place(w, ANCESTOR, sizeof ANCESTOR, below(w, N));
  w->seeded++;
}

// Лагуна. В открытом море хозяева рано или поздно вырабатывают защиту, и паразиты вымирают навсегда. Поэтому одна четверть поля
// всегда моложе остальных: она пересыхает, отгораживается и заселяется первым предком. История в ней идёт заново,
// каждый раз по-другому, а потом стена исчезает, и всё, что там выросло, выходит в море.
void aq_lagoon(World *w) {
  int old = w->lagoon, me = 0;
  for (int i = 1; X(w)->hero && i < MAXC; i++) if (w->c[i].size && w->c[i].uid == X(w)->hero) me = i;
  do w->lagoon = (old + 1 + below(w, 3)) % 4; while (me && w->lagoon == pool(w->c[me].start));   // дом игрока не осушаем
  w->lagoon_until = w->round + LAGOON;
  int l0 = w->lagoon * QUARTER;
  for (int a = l0; a < l0 + QUARTER; a++) { if (w->owner[a]) kill(w, w->owner[a]); w->soup[a] = below(w, 32); }
  for (int i = 0; i < 4; i++) aq_place(w, ANCESTOR, sizeof ANCESTOR, l0 + below(w, QUARTER - MAXLEN));
}

size_t aq_size(void) { return sizeof(World); }                     // столько пишется на диск
size_t aq_room(void) { return sizeof(World) + sizeof(Extra); }     // столько нужно в памяти

void aq_init(World *w, uint64_t rng) {
  hilbert();
  memset(w, 0, aq_room());
  w->version = VERSION; w->lagoon = -1; w->bytes = sizeof *w; w->rng = rng * 0x9E3779B97F4A7C15ull | 1;
  for (int i = MAXC - 1; i > 0; i--) w->freec[w->nfree++] = i;
  for (int i = 0; i < 20; i++) rnd(w);
  for (int i = 0; i < N; i++) w->soup[i] = below(w, 32);
  w->lagoon_until = LAGOON;
  seed(w);
}

// Исполнить не меньше budget команд. Возвращает, сколько вышло.
double aq_step(World *w, double budget) {
  double done = 0;
  while (done < budget) {
    if (++w->cursor >= MAXC) {
      w->cursor = 0; w->round++; prices(w);
      for (int k = 0; k < 8; k++) w->soup[below(w, N)] = below(w, 32);  // космические лучи
      if (w->round % 50 == 0) wake(w);
      if (w->round >= w->lagoon_until) aq_lagoon(w);
      if (w->alive < 3) seed(w);                                   // жизнь погибла совсем: подселяем предка и считаем это
      continue;
    }
    Creature *c = &w->c[w->cursor];
    if (!c->size) { done += 0.05; continue; }
    if (X(w)->beast && c->uid == X(w)->beast) { done++; continue; }     // чудовище водит homebox, само оно не живёт и не плодится
    float off = logf(c->size) - best_length(w, c->start);
    float n = c->size * expf(-off * off) * (0.5f + below(w, 1024) / 1024.f);
    if (w->winter) n *= 0.35f;
    if (dry(w, c->start)) { n *= 0.2f; if (!below(w, 60)) { kill(w, w->cursor); continue; } }
    const uint8_t *p = GEAR(w, w->cursor);
    const Extra *x = X(w);
    if (x->ice > 0 && lat[c->start] > 1 - x->ice * 1.02f) {         // подо льдом почти не живут; панцирь и сердце помогают
      int warm = p[SHELL] + p[HEART]; n *= warm ? 0.3f + 0.15f * warm : 0.15f; if (c->uid != x->hero && !below(w, 40 + 60 * warm)) { kill(w, w->cursor); continue; } }
    if (x->flood > 0 && high[c->start] > 0 && high[c->start] < x->flood * 0.32f) {   // затопленная суша: держится тот, у кого парус или стая
      int swim = p[SAIL] + p[HERD]; n *= swim ? 0.8f : 0.2f; if (c->uid != x->hero && !swim && !below(w, 50)) { kill(w, w->cursor); continue; } }
    uint64_t any; memcpy(&any, p, sizeof any);
    if (any) {                                    // части тела стоят ходов, лист их добавляет
      float cost = 0;
      for (int q = 0; q < PARTS; q++) cost += p[q] * X(w)->price[q];
      n *= (1 + 0.2f * p[LEAF] * (w->winter ? -1 : light(w, c->start))) / (1 + cost);
      if (p[JAW] && c->uid != X(w)->hero && X(w)->law != PEACE && below(w, 15) < p[JAW]) { hunt(w, w->cursor); if (!c->size) continue; }
    }
    uint32_t *food = &X(w)->food[w->cursor];
    if (*food && c->uid != X(w)->hero) { float eat = c->size * 2.f < *food ? c->size * 2.f : *food; n += eat; *food -= (uint32_t)eat; }
    int k = (int)n + 1;
    slice(w, w->cursor, k);
    done += k; w->age += k;
  }
  return done;
}

void aq_drought(World *w, float x, float y, float r, int rounds) { w->dry_x = x; w->dry_y = y; w->dry_r = r; w->dry_until = w->round + rounds; }
void aq_winter(World *w, int on) { w->winter = on != 0; }

int aq_meteor(World *w, float x, float y, float r) {
  int dead = 0;
  for (int a = 0; a < N; a++) {
    float dx = hx[a] - x, dy = hy[a] - y;
    if (dx * dx + dy * dy >= r * r) continue;
    if (w->owner[a]) { kill(w, w->owner[a]); dead++; }
    w->soup[a] = below(w, 32);
  }
  return dead;
}

// ---------- глава рода и чудовище ----------
static int by_uid(const World *w, uint32_t uid) {
  for (int i = 1; uid && i < MAXC; i++) if (w->c[i].size && w->c[i].uid == uid) return i;
  return 0;
}

static float apart(int a, int b) { float x = (float)hx[a] - hx[b], y = (float)hy[a] - hy[b]; return sqrtf(x * x + y * y); }

// Глава рода. Его не вытесняют соседи, ходы за него выбирает homebox. Съесть его могут.
int aq_hero(World *w, uint32_t uid) { X(w)->hero = by_uid(w, uid) ? uid : 0; return X(w)->hero != 0; }

int aq_beast(World *w, uint32_t uid) { X(w)->beast = by_uid(w, uid) ? uid : 0; return X(w)->beast != 0; }

void aq_law(World *w, int law) { X(w)->law = law; }

// Большие события. Homebox раз в секунду говорит, где они сейчас: лёд и вода от 0 до 1, раскол да или нет.
void aq_eon(World *w, float ice, float flood, int split) { X(w)->ice = ice; X(w)->flood = flood; X(w)->split = split != 0; }
void aq_burst(World *w, int rounds) { X(w)->burst = w->round + rounds; }   // гамма-вспышка: столько кругов каждый четвёртый рождается другим
uint32_t aq_freaks(const World *w) { return X(w)->freaks; }

void aq_slay(World *w, uint32_t uid) { int id = by_uid(w, uid); if (id) kill(w, id); }

int aq_odds(const World *w, uint32_t hunter, uint32_t prey) { int a = by_uid(w, hunter), b = by_uid(w, prey); return a && b && a != b ? (int)(100 * odds(w, a, b) + 0.5f) : -1; }

// 1 съел, 0 не вышло, -1 погиб сам, -2 кого-то уже нет
int aq_bite(World *w, uint32_t hunter, uint32_t prey) { int a = by_uid(w, hunter), b = by_uid(w, prey); return a && b && a != b ? bite(w, a, b) : -2; }

// Запас ходов одной программы; add меняет его, ниже нуля не опускается.
uint32_t aq_food(World *w, uint32_t uid, int add) {
  int id = by_uid(w, uid);
  if (!id) return 0;
  int64_t v = (int64_t)X(w)->food[id] + add;
  return X(w)->food[id] = v < 0 ? 0 : v > 1000000 ? 1000000 : v;
}

// Переползти: тело целиком копируется в ближайшую к цели дыру, не дальше far от себя. 0: некуда.
int aq_move(World *w, uint32_t uid, float x, float y, float far) {
  int id = by_uid(w, uid), best = -1; float low = 1e9f;
  if (!id) return 0;
  Creature *c = &w->c[id];
  float dx = hx[c->start] - x, dy = hy[c->start] - y; low = sqrtf(dx * dx + dy * dy) - 2;   // хотя бы чуть ближе, чем сейчас
  for (int a = 0; a < N;) {
    if (w->owner[a]) { int s, z; block(w, a, &s, &z); a = s + z; continue; }
    int b = a;
    while (b < N && !w->owner[b]) b++;
    for (int p = a; p + c->size <= b; p += 4) {
      float ux = hx[p] - x, uy = hy[p] - y, d = sqrtf(ux * ux + uy * uy);
      if (d < low && apart(p, c->start) <= far && pool(p) == pool(p + c->size - 1) && !(X(w)->split && walled(w, p, c->start))) { low = d; best = p; }
    }
    a = b;
  }
  if (best < 0) return 0;
  if (c->dsize) { fill(w, c->dstart, c->dsize, 0); c->dsize = 0; }
  memcpy(w->soup + best, w->soup + c->start, c->size);
  fill(w, c->start, c->size, 0); fill(w, best, c->size, id);
  c->start = c->ip = best; c->sp = 0; c->wrote = c->own = c->alien = c->kin = c->stolen = 0;
  memset(c->r, 0, sizeof c->r); memset(c->st, 0, sizeof c->st);
  return 1;
}

// Чудовище не ищет дыру: ложится на ближайшее к цели место и давит всех, кто там стоял. Возвращает, скольких, -1: не вышло.
int aq_crash(World *w, uint32_t uid, float x, float y, float far) {
  int id = by_uid(w, uid), best = -1, dead = 0; float low = 1e9f;
  if (!id) return -1;
  Creature *c = &w->c[id];
  int size = c->size;
  for (int p = 0; p + size <= N; p += 8) {
    float ux = hx[p] - x, uy = hy[p] - y, d = sqrtf(ux * ux + uy * uy);
    if (d < low && apart(p, c->start) <= far && pool(p) == pool(p + size - 1) && !(X(w)->split && walled(w, p, c->start))) { low = d; best = p; }
  }
  if (best < 0) return -1;
  uint8_t body[MAXLEN]; memcpy(body, w->soup + c->start, size);
  for (int a = best; a < best + size; a++) if (w->owner[a] && w->owner[a] != id) {
    if (w->c[w->owner[a]].uid == X(w)->hero) return -1;
    kill(w, w->owner[a]); dead++;
  }
  if (c->dsize) { fill(w, c->dstart, c->dsize, 0); c->dsize = 0; }
  fill(w, c->start, size, 0); memcpy(w->soup + best, body, size); fill(w, best, size, id);
  c->start = c->ip = best;
  return dead;
}

// Потомок с заданным телом рядом с родителем. Возвращает uid, 0: нет места.
uint32_t aq_child(World *w, uint32_t uid, const uint8_t *code, int len) {
  int id = by_uid(w, uid), at;
  if (!id || len < MINLEN || len > MAXLEN || (at = room(w, id, len)) < 0) return 0;
  for (int i = 0; i < len; i++) w->soup[at + i] = code[i] & 31;
  int kid = birth(w, at, len, w->c[id].geno);
  if (kid) w->c[id].births++;
  return kid ? w->c[kid].uid : 0;
}

// Накормить всех из видов, отмеченных в mine (по номеру места вида): каждому запас ходов.
int aq_feed(World *w, const uint8_t *mine, int food) {
  int n = 0;
  for (int i = 1; i < MAXC; i++) if (w->c[i].size && mine[w->g[w->c[i].geno].species]) { X(w)->food[i] += food; n++; }
  return n;
}

// Самый удачливый дикий хищник: не меньше трёх побед, не из отмеченных видов.
uint32_t aq_terror(const World *w, const uint8_t *mine, uint32_t *kills) {
  int best = 0;
  for (int i = 1; i < MAXC; i++) if (w->c[i].size && GEAR(w, i)[JAW] && !mine[w->g[w->c[i].geno].species] && X(w)->kills[i] >= (best ? X(w)->kills[best] + 1 : 3)) best = i;
  *kills = X(w)->kills[best];
  return best ? w->c[best].uid : 0;
}

// Проба в пустом мире без ошибок копирования: за сколько команд программа делает двух точных потомков. 0: не умеет.
int aq_trial(World *w, const uint8_t *code, int len) {
  aq_init(w, 1);
  for (int i = 1; i < MAXC; i++) if (w->c[i].size) kill(w, i);
  memset(w->soup, IFZ, N);
  X(w)->still = 1;
  if (len < MINLEN || len > MAXLEN) return 0;
  int id = aq_place(w, code, len, N / 8), born = w->births;
  if (!id) return 0;
  for (int k = 0; k < 40000; k++) {
    slice(w, id, 1);
    if ((int)w->births == born + 2) return w->g[w->c[id].geno].alive == 3 ? k : 0;
  }
  return 0;
}

int aq_bites(const World *w, Bite *o) { memcpy(o, X(w)->bite, sizeof X(w)->bite); return X(w)->bites; }

// ---------- наружу ----------
typedef struct { uint32_t uid; int32_t start; uint16_t size, species, host, dsize; int32_t dstart; uint32_t parts; } Out;   // parts: по два бита на часть

// Живые организмы. dstart и dsize: место, куда мать сейчас переписывает потомка. host: номер в этом же списке плюс один, если организм сейчас исполняет чужой код.
int aq_creatures(const World *w, Out *o) {
  static uint16_t pos[MAXC];
  int n = 0;
  for (int i = 1; i < MAXC; i++) if (w->c[i].size) pos[i] = ++n; else pos[i] = 0;
  for (int i = 1; i < MAXC; i++) {
    const Creature *c = &w->c[i];
    if (!c->size) continue;
    int h = w->owner[c->ip]; 
    Out *p = &o[pos[i] - 1];
    p->uid = c->uid; p->start = c->start; p->size = c->size; p->species = w->g[c->geno].species;
    p->host = h && h != i ? pos[h] : 0; p->dstart = c->dstart; p->dsize = c->dsize; p->parts = 0;
    for (int k = 0; k < PARTS; k++) p->parts |= (uint32_t)GEAR(w, i)[k] << 2 * k;
  }
  return n;
}

typedef struct { uint32_t uid, age, births, errors, wrote, dsize, size, start, species, steps; } OutC;

// Одна программа вблизи и всё, что она исполнила с прошлого взгляда. 0: такой уже нет в живых.
int aq_watch(const World *w, uint32_t uid, OutC *o, Step *steps) {
  if (eye.uid != uid) { eye.uid = uid; eye.n = 0; }
  for (int i = 1; uid && i < MAXC; i++) {
    const Creature *c = &w->c[i];
    if (!c->size || c->uid != uid) continue;
    *o = (OutC){ uid, w->round - c->born, c->births, c->errors, c->wrote, c->dsize, c->size, c->start, w->g[c->geno].species, eye.n };
    memcpy(steps, eye.s, eye.n * sizeof *steps);
    eye.n = 0;
    return 1;
  }
  eye.uid = eye.n = 0;
  return 0;
}

typedef struct { uint32_t id, parent, genus, alive, peak, births, gen; float hue; double born, died, own, alien, kin, taken; uint16_t slot, len; uint8_t code[MAXLEN]; } OutS;

int aq_species(const World *w, OutS *o, int floor) {
  int n = 0;
  for (int i = 1; i < MAXS; i++) {
    const Species *s = &w->s[i];
    if (!s->used || (int)s->peak < floor) continue;
    o[n] = (OutS){ s->id, s->parent, s->genus, s->alive, s->peak, s->births, s->gen, s->hue, s->born, s->died, s->own, s->alien, s->kin, s->taken, i, s->len, {0} };
    memcpy(o[n++].code, s->code, MAXLEN);
  }
  return n;
}

typedef struct { double age; uint32_t round, alive, births, deaths, stolen, seeded, dry_left, winter; float dry_x, dry_y, dry_r; uint32_t used, genomes; int32_t lagoon; } OutW;

void aq_world(const World *w, OutW *o) {
  uint32_t used = 0, g = 0;
  for (int i = 0; i < N; i++) used += w->owner[i] != 0;
  for (int i = 1; i < MAXG; i++) g += w->g[i].alive > 0;
  *o = (OutW){ w->age, w->round, w->alive, w->births, w->deaths, w->stolen, w->seeded, w->dry_until > w->round ? w->dry_until - w->round : 0, w->winter,
               w->dry_x, w->dry_y, w->dry_r, used, g, w->lagoon };
}

// Части тел после чтения с диска выводим заново.
void aq_wake(World *w) {
  memset(X(w), 0, sizeof(Extra));
  for (int i = 1; i < MAXC; i++) if (w->c[i].size) { const Genome *g = &w->g[w->c[i].geno]; parts_of(g->code, g->len, X(w)->part[w->c[i].geno]); }
  prices(w);
}

// Проверка целого мира после чтения с диска: 0 если всё сходится.
int aq_check(const World *w) {
  hilbert();
  if (w->version != VERSION || w->bytes != sizeof *w) return 1;
  uint32_t alive = 0, cells = 0, used = 0;
  if (w->nfree >= MAXC || w->lagoon < -1 || w->lagoon > 3) return 2;
  for (int i = 0; i < N; i++) { if (w->soup[i] > 31 || w->owner[i] >= MAXC) return 3; used += w->owner[i] != 0; }
  for (int i = 1; i < MAXC; i++) {
    const Creature *c = &w->c[i];
    if (!c->size) continue;
    alive++;
    if (c->size < MINLEN || c->size > MAXLEN || c->start < 0 || c->start + c->size > N || c->dsize < 0 || c->dsize > MAXLEN || c->dstart < 0 || c->dstart + c->dsize > N) return 4;
    if (c->ip < 0 || c->ip >= N || c->sp < 0 || c->sp >= STACK || !c->geno || c->geno >= MAXG || !w->g[c->geno].species || w->g[c->geno].species >= MAXS) return 5;
    for (int k = 0; k < c->size; k++) if (w->owner[c->start + k] != i) return 6;
    for (int k = 0; k < c->dsize; k++) if (w->owner[c->dstart + k] != i) return 7;
    cells += c->size + c->dsize;
  }
  return alive != w->alive || alive + w->nfree != MAXC - 1 ? 8 : cells != used ? 9 : 0;
}
