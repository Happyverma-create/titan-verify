#include <bits/stdc++.h>
using namespace std;

struct Pt { int x, y; };
struct Fish { int x, y, val; };

static inline uint64_t xorshift64(uint64_t &s) {
    s ^= s << 13; s ^= s >> 7; s ^= s << 17; return s;
}
static inline double rand01(uint64_t &s) {
    return (xorshift64(s) >> 11) * (1.0 / 9007199254740992.0);
}

// Precomputed 256-entry 8-neighborhood digital topology LUT:
// Guarantees single 4-connected component, ZERO holes, and ZERO 2x2 checkerboard pinch vertices.
static uint8_t CAN_ADD[256], CAN_REM[256];

static void init_lut() {
    for (int m = 0; m < 256; ++m) {
        int ortho = m & 0x55; // bits 0(S), 2(E), 4(N), 6(W)
        if (ortho == 0 || ortho == 0x55) continue;
        int trans = 0;
        for (int i = 0; i < 8; ++i) {
            if (((m >> i) & 1) != ((m >> ((i + 1) & 7)) & 1)) ++trans;
        }
        if (trans != 2) continue;
        bool pinch_add =
            (!(m & 1) && !(m & 4) && (m & 2)) ||
            (!(m & 4) && !(m & 16) && (m & 8)) ||
            (!(m & 16) && !(m & 64) && (m & 32)) ||
            (!(m & 64) && !(m & 1) && (m & 128));
        bool pinch_rem =
            ((m & 1) && (m & 4) && !(m & 2)) ||
            ((m & 4) && (m & 16) && !(m & 8)) ||
            ((m & 16) && (m & 64) && !(m & 32)) ||
            ((m & 64) && (m & 1) && !(m & 128));
        if (!pinch_add) CAN_ADD[m] = 1;
        if (!pinch_rem) CAN_REM[m] = 1;
    }
}

struct GridState {
    int W, H;
    vector<int> xs, ys;
    vector<int> dx, dy;
    vector<int> cell_val;
    vector<uint8_t> sel;
    int score = 0, perim = 0, verts = 0, sel_cnt = 0;

    inline uint8_t at(int r, int c) const {
        return (r >= 0 && r < H && c >= 0 && c < W) ? sel[r * W + c] : 0;
    }
    inline int corner_is_v(int vr, int vc) const {
        int s = at(vr - 1, vc - 1) + at(vr - 1, vc) + at(vr, vc - 1) + at(vr, vc);
        return (s == 1 || s == 3) ? 1 : 0;
    }
    inline uint8_t mask8(int r, int c) const {
        uint8_t m = 0;
        if (at(r - 1, c))     m |= 1;
        if (at(r - 1, c + 1)) m |= 2;
        if (at(r, c + 1))     m |= 4;
        if (at(r + 1, c + 1)) m |= 8;
        if (at(r + 1, c))     m |= 16;
        if (at(r + 1, c - 1)) m |= 32;
        if (at(r, c - 1))     m |= 64;
        if (at(r - 1, c - 1)) m |= 128;
        return m;
    }

    void build(const vector<int> &gx, const vector<int> &gy, const vector<Fish> &fish) {
        xs = gx; ys = gy;
        W = (int)xs.size() - 1; H = (int)ys.size() - 1;
        dx.resize(W); dy.resize(H);
        for (int c = 0; c < W; ++c) dx[c] = xs[c + 1] - xs[c];
        for (int r = 0; r < H; ++r) dy[r] = ys[r + 1] - ys[r];
        cell_val.assign(W * H, 0);
        sel.assign(W * H, 0);
        for (const auto &f : fish) {
            int c = (int)(upper_bound(xs.begin(), xs.end(), f.x) - xs.begin()) - 1;
            int r = (int)(upper_bound(ys.begin(), ys.end(), f.y) - ys.begin()) - 1;
            c = clamp(c, 0, W - 1); r = clamp(r, 0, H - 1);
            cell_val[r * W + c] += f.val;
        }
    }

    void recompute_stats() {
        score = perim = verts = sel_cnt = 0;
        for (int r = 0; r < H; ++r) {
            for (int c = 0; c < W; ++c) {
                if (!sel[r * W + c]) continue;
                ++sel_cnt;
                score += cell_val[r * W + c];
                if (!at(r - 1, c)) perim += dx[c];
                if (!at(r + 1, c)) perim += dx[c];
                if (!at(r, c - 1)) perim += dy[r];
                if (!at(r, c + 1)) perim += dy[r];
            }
        }
        for (int vr = 0; vr <= H; ++vr)
            for (int vc = 0; vc <= W; ++vc)
                verts += corner_is_v(vr, vc);
    }

    void init_best_rect() {
        // O(H^2 * W) 2D Kadane for strongest valid rectangular seed
        int best_s = -1e9, br1 = 0, br2 = 0, bc1 = 0, bc2 = 0;
        vector<int> col(W);
        for (int r1 = 0; r1 < H; ++r1) {
            fill(col.begin(), col.end(), 0);
            for (int r2 = r1; r2 < H; ++r2) {
                int hlen = ys[r2 + 1] - ys[r1];
                if (2 * hlen >= 390000) break;
                for (int c = 0; c < W; ++c) col[c] += cell_val[r2 * W + c];
                int cur = 0, c1 = 0;
                for (int c2 = 0; c2 < W; ++c2) {
                    if (cur <= 0) { cur = col[c2]; c1 = c2; }
                    else cur += col[c2];
                    int wlen = xs[c2 + 1] - xs[c1];
                    if (cur > best_s && 2 * (wlen + hlen) <= 395000) {
                        best_s = cur; br1 = r1; br2 = r2; bc1 = c1; bc2 = c2;
                    }
                }
            }
        }
        fill(sel.begin(), sel.end(), 0);
        for (int r = br1; r <= br2; ++r)
            for (int c = bc1; c <= bc2; ++c)
                sel[r * W + c] = 1;
        recompute_stats();
    }

    void run_sa(double duration_sec, double t_start, double t_end, uint64_t &rng, int max_v = 960, int max_p = 398000) {
        auto t0 = chrono::steady_clock::now();
        vector<int> frontier;
        vector<uint8_t> in_front(W * H, 0);
        auto push_cand = [&](int r, int c) {
            if (r < 0 || r >= H || c < 0 || c >= W) return;
            int id = r * W + c;
            if (!in_front[id]) { in_front[id] = 1; frontier.push_back(id); }
        };
        for (int r = 0; r < H; ++r) {
            for (int c = 0; c < W; ++c) {
                if (sel[r * W + c]) {
                    uint8_t m = mask8(r, c);
                    if ((m & 0x55) != 0x55) {
                        push_cand(r, c);
                        push_cand(r - 1, c); push_cand(r + 1, c);
                        push_cand(r, c - 1); push_cand(r, c + 1);
                    }
                }
            }
        }

        int best_sc = score;
        vector<uint8_t> best_sel = sel;
        double temp = t_start;
        double log_ratio = log(t_end / t_start);
        int iter = 0;
        while (!frontier.empty()) {
            if ((iter & 4095) == 0) {
                double el = chrono::duration<double>(chrono::steady_clock::now() - t0).count();
                if (el >= duration_sec) break;
                double frac = el / duration_sec;
                temp = t_start * exp(log_ratio * frac);
            }
            ++iter;
            int idx = (int)(xorshift64(rng) % frontier.size());
            int id = frontier[idx];
            int r = id / W, c = id % W;
            uint8_t cur = sel[id];
            uint8_t m = mask8(r, c);
            bool ok = cur ? (sel_cnt > 1 && CAN_REM[m]) : CAN_ADD[m];
            if (!ok) {
                if ((m & 0x55) == 0 || (m & 0x55) == 0x55) {
                    in_front[id] = 0;
                    frontier[idx] = frontier.back();
                    frontier.pop_back();
                }
                continue;
            }
            int sign = cur ? -1 : 1;
            int ds = sign * cell_val[id];
            int dp = 0;
            dp += (at(r - 1, c) ? -sign : sign) * dx[c];
            dp += (at(r + 1, c) ? -sign : sign) * dx[c];
            dp += (at(r, c - 1) ? -sign : sign) * dy[r];
            dp += (at(r, c + 1) ? -sign : sign) * dy[r];
            int np = perim + dp;
            if (np > max_p) continue;

            int v_before = corner_is_v(r, c) + corner_is_v(r, c + 1) + corner_is_v(r + 1, c) + corner_is_v(r + 1, c + 1);
            sel[id] ^= 1;
            int v_after = corner_is_v(r, c) + corner_is_v(r, c + 1) + corner_is_v(r + 1, c) + corner_is_v(r + 1, c + 1);
            int nv = verts + (v_after - v_before);
            if (nv > max_v) { sel[id] ^= 1; continue; }

            // Mild regularization when approaching perimeter/vertex caps so SA stays nimble
            double pen_old = (perim > 365000 ? 0.0012 * (perim - 365000) : 0.0) + (verts > 860 ? 0.25 * (verts - 860) : 0.0);
            double pen_new = (np > 365000 ? 0.0012 * (np - 365000) : 0.0) + (nv > 860 ? 0.25 * (nv - 860) : 0.0);
            double delta = (double)ds - (pen_new - pen_old);

            if (delta >= 0.0 || rand01(rng) < exp(delta / temp)) {
                score += ds; perim = np; verts = nv; sel_cnt += sign;
                if (score > best_sc) { best_sc = score; best_sel = sel; }
                for (int dr = -1; dr <= 1; ++dr)
                    for (int dc = -1; dc <= 1; ++dc)
                        push_cand(r + dr, c + dc);
            } else {
                sel[id] ^= 1;
            }
        }
        sel = move(best_sel);
        recompute_stats();
    }

    vector<Pt> extract_polygon() const {
        int W1 = W + 1, H1 = H + 1;
        vector<int> nxt(W1 * H1, -1);
        int start = -1;
        auto vid = [&](int vr, int vc) { return vr * W1 + vc; };
        for (int r = 0; r < H; ++r) {
            for (int c = 0; c < W; ++c) {
                if (!sel[r * W + c]) continue;
                if (!at(r - 1, c)) { int u = vid(r, c);     nxt[u] = vid(r, c + 1);     if (start == -1) start = u; }
                if (!at(r, c + 1)) { int u = vid(r, c + 1); nxt[u] = vid(r + 1, c + 1); if (start == -1) start = u; }
                if (!at(r + 1, c)) { int u = vid(r + 1, c + 1); nxt[u] = vid(r + 1, c); if (start == -1) start = u; }
                if (!at(r, c - 1)) { int u = vid(r + 1, c); nxt[u] = vid(r, c);         if (start == -1) start = u; }
            }
        }
        if (start == -1) return {{0, 0}, {10, 0}, {10, 10}, {0, 10}};
        vector<Pt> raw;
        int cur = start;
        do {
            raw.push_back({xs[cur % W1], ys[cur / W1]});
            cur = nxt[cur];
        } while (cur != -1 && cur != start && (int)raw.size() <= W1 * H1 + 5);

        vector<Pt> poly;
        int R = (int)raw.size();
        for (int i = 0; i < R; ++i) {
            Pt a = raw[(i - 1 + R) % R], b = raw[i], c = raw[(i + 1) % R];
            if ((a.x == b.x && b.x == c.x) || (a.y == b.y && b.y == c.y)) continue;
            poly.push_back(b);
        }
        return poly;
    }
};

// Exact AtCoder validator & scorer (handles on-edge inclusion, self-intersection, foldback, bounds, perimeter)
static bool seg_hit(Pt a, Pt b, Pt c, Pt d) {
    bool ah = (a.y == b.y), ch = (c.y == d.y);
    if (ah && ch) return a.y == c.y && max(min(a.x, b.x), min(c.x, d.x)) <= min(max(a.x, b.x), max(c.x, d.x));
    if (!ah && !ch) return a.x == c.x && max(min(a.y, b.y), min(c.y, d.y)) <= min(max(a.y, b.y), max(c.y, d.y));
    if (!ah && ch) { swap(a, c); swap(b, d); }
    return min(a.x, b.x) <= c.x && c.x <= max(a.x, b.x) && min(c.y, d.y) <= a.y && a.y <= max(c.y, d.y);
}

static int exact_eval_poly(const vector<Pt> &P, const vector<Fish> &fish, long long &out_perim) {
    int M = (int)P.size();
    if (M < 4 || M > 1000) return -1;
    unordered_set<long long> seen;
    seen.reserve(M * 2);
    long long perim = 0;
    for (int i = 0; i < M; ++i) {
        if (P[i].x < 0 || P[i].x > 100000 || P[i].y < 0 || P[i].y > 100000) return -1;
        if (!seen.insert((long long)P[i].x * 100001LL + P[i].y).second) return -1;
        Pt a = P[i], b = P[(i + 1) % M], c = P[(i + 2) % M];
        long long dx1 = b.x - a.x, dy1 = b.y - a.y, dx2 = c.x - b.x, dy2 = c.y - b.y;
        if ((dx1 == 0) == (dy1 == 0)) return -1;
        if (dx1 * dx2 + dy1 * dy2 < 0) return -1;
        perim += llabs(dx1) + llabs(dy1);
    }
    if (perim > 400000) return -1;
    for (int i = 0; i < M; ++i) {
        for (int j = i + 2; j < M; ++j) {
            if (i == 0 && j == M - 1) continue;
            if (seg_hit(P[i], P[(i + 1) % M], P[j], P[(j + 1) % M])) return -1;
        }
    }
    out_perim = perim;
    struct VE { int x, y1, y2; };
    struct HE { int y, x1, x2; };
    vector<VE> ve; vector<HE> he;
    int minx = 1e9, maxx = -1, miny = 1e9, maxy = -1;
    for (int i = 0; i < M; ++i) {
        Pt a = P[i], b = P[(i + 1) % M];
        minx = min(minx, a.x); maxx = max(maxx, a.x);
        miny = min(miny, a.y); maxy = max(maxy, a.y);
        if (a.x == b.x) ve.push_back({a.x, min(a.y, b.y), max(a.y, b.y)});
        else he.push_back({a.y, min(a.x, b.x), max(a.x, b.x)});
    }
    int net = 0;
    for (const auto &f : fish) {
        if (f.x < minx || f.x > maxx || f.y < miny || f.y > maxy) continue;
        bool on = false;
        for (const auto &e : he) if (e.y == f.y && e.x1 <= f.x && f.x <= e.x2) { on = true; break; }
        if (!on) for (const auto &e : ve) if (e.x == f.x && e.y1 <= f.y && f.y <= e.y2) { on = true; break; }
        bool in = on;
        if (!on) {
            int cr = 0;
            for (const auto &e : ve) if (e.x > f.x && e.y1 <= f.y && f.y < e.y2) cr ^= 1;
            in = (cr == 1);
        }
        if (in) net += f.val;
    }
    return max(0, net + 1);
}

// Phase 3: Exact 1-Pixel Continuous-Integer Edge-Sliding + Notch-Carving + Notch-Collapsing
static vector<Pt> refine_polygon_exact(vector<Pt> P, const vector<Fish> &fish_x, const vector<Fish> &fish_y, double deadline_sec, chrono::steady_clock::time_point t_global, uint64_t &rng) {
    auto elapsed = [&]() { return chrono::duration<double>(chrono::steady_clock::now() - t_global).count(); };
    long long perim = 0;
    int cur_score = exact_eval_poly(P, fish_x, perim);
    if (cur_score < 0) return P;

    auto safe_h_range = [&](int i, int x_lo, int x_hi, int y0, int py_prev, int py_next) -> pair<int, int> {
        int M = (int)P.size();
        int ymin = 0, ymax = 100000;
        if (py_prev < y0) ymin = max(ymin, py_prev + 1); else ymax = min(ymax, py_prev - 1);
        if (py_next < y0) ymin = max(ymin, py_next + 1); else ymax = min(ymax, py_next - 1);
        int i_prev = (i - 1 + M) % M, i_next = (i + 1) % M;
        for (int j = 0; j < M; ++j) {
            if (j == i || j == i_prev || j == i_next) continue;
            Pt c = P[j], d = P[(j + 1) % M];
            int ex1 = min(c.x, d.x), ex2 = max(c.x, d.x);
            if (ex2 < x_lo || ex1 > x_hi) continue;
            int ey1 = min(c.y, d.y), ey2 = max(c.y, d.y);
            if (ey2 < y0) ymin = max(ymin, ey2 + 1);
            else if (ey1 > y0) ymax = min(ymax, ey1 - 1);
            else return {1, 0};
        }
        return {ymin, ymax};
    };

    auto safe_v_range = [&](int i, int y_lo, int y_hi, int x0, int px_prev, int px_next) -> pair<int, int> {
        int M = (int)P.size();
        int xmin = 0, xmax = 100000;
        if (px_prev < x0) xmin = max(xmin, px_prev + 1); else xmax = min(xmax, px_prev - 1);
        if (px_next < x0) xmin = max(xmin, px_next + 1); else xmax = min(xmax, px_next - 1);
        int i_prev = (i - 1 + M) % M, i_next = (i + 1) % M;
        for (int j = 0; j < M; ++j) {
            if (j == i || j == i_prev || j == i_next) continue;
            Pt c = P[j], d = P[(j + 1) % M];
            int ey1 = min(c.y, d.y), ey2 = max(c.y, d.y);
            if (ey2 < y_lo || ey1 > y_hi) continue;
            int ex1 = min(c.x, d.x), ex2 = max(c.x, d.x);
            if (ex2 < x0) xmin = max(xmin, ex2 + 1);
            else if (ex1 > x0) xmax = min(xmax, ex1 - 1);
            else return {1, 0};
        }
        return {xmin, xmax};
    };

    // Exact 1D sweep along a horizontal edge (CCW): returns {best_gain, best_y, dp}
    auto best_h_slide = [&](int ax, int bx, int y0, int py_prev, int py_next, int ymin, int ymax, long long rem_perim, double perim_w) -> tuple<double, int, int, long long> {
        int x_lo = min(ax, bx), x_hi = max(ax, bx);
        bool is_bottom = (ax < bx); // CCW: bottom edge -> interior is y >= y0
        int py_lo = (ax < bx) ? py_prev : py_next;
        int py_hi = (ax < bx) ? py_next : py_prev;
        auto it1 = lower_bound(fish_x.begin(), fish_x.end(), x_lo, [](const Fish &f, int v){ return f.x < v; });
        auto it2 = upper_bound(fish_x.begin(), fish_x.end(), x_hi, [](int v, const Fish &f){ return v < f.x; });

        double best_obj = 0.0;
        int best_gain = 0, best_y = y0;
        long long best_dp = 0;

        auto eval_dp = [&](int yn) -> long long {
            return (llabs(yn - py_prev) - llabs(y0 - py_prev)) + (llabs(yn - py_next) - llabs(y0 - py_next));
        };

        // Sweep DOWN: yn in [ymin, y0 - 1]
        if (ymin < y0) {
            int qx1 = x_lo + (py_lo < y0 ? 1 : 0);
            int qx2 = x_hi - (py_hi < y0 ? 1 : 0);
            vector<pair<int, int>> ev;
            if (qx1 <= qx2) {
                for (auto it = it1; it != it2; ++it) {
                    if (it->x < qx1 || it->x > qx2) continue;
                    if (is_bottom) {
                        if (it->y >= ymin && it->y <= y0 - 1) ev.push_back({it->y, it->val});
                    } else {
                        if (it->y >= ymin + 1 && it->y <= y0) ev.push_back({it->y - 1, -it->val});
                    }
                }
            }
            sort(ev.begin(), ev.end(), [](auto &u, auto &v){ return u.first > v.first; });
            int acc = 0;
            // Check shrinking boundary with zero fish if it saves perimeter
            auto consider = [&](int yn, int g) {
                if (yn < ymin || yn >= y0) return;
                long long dp = eval_dp(yn);
                if (dp > rem_perim) return;
                double obj = (double)g - perim_w * (double)dp;
                if (obj > best_obj + 1e-9) { best_obj = obj; best_gain = g; best_y = yn; best_dp = dp; }
            };
            consider(ymin, 0);
            size_t k = 0;
            while (k < ev.size()) {
                int cy = ev[k].first;
                consider(cy + 1, acc);
                while (k < ev.size() && ev[k].first == cy) { acc += ev[k].second; ++k; }
                consider(cy, acc);
            }
            consider(ymin, acc);
        }

        // Sweep UP: yn in [y0 + 1, ymax]
        if (ymax > y0) {
            int qx1 = x_lo + (py_lo > y0 ? 1 : 0);
            int qx2 = x_hi - (py_hi > y0 ? 1 : 0);
            vector<pair<int, int>> ev;
            if (qx1 <= qx2) {
                for (auto it = it1; it != it2; ++it) {
                    if (it->x < qx1 || it->x > qx2) continue;
                    if (!is_bottom) { // top edge moving up expands
                        if (it->y >= y0 + 1 && it->y <= ymax) ev.push_back({it->y, it->val});
                    } else { // bottom edge moving up shrinks
                        if (it->y >= y0 && it->y <= ymax - 1) ev.push_back({it->y + 1, -it->val});
                    }
                }
            }
            sort(ev.begin(), ev.end());
            int acc = 0;
            auto consider = [&](int yn, int g) {
                if (yn <= y0 || yn > ymax) return;
                long long dp = eval_dp(yn);
                if (dp > rem_perim) return;
                double obj = (double)g - perim_w * (double)dp;
                if (obj > best_obj + 1e-9) { best_obj = obj; best_gain = g; best_y = yn; best_dp = dp; }
            };
            consider(ymax, 0);
            size_t k = 0;
            while (k < ev.size()) {
                int cy = ev[k].first;
                consider(cy - 1, acc);
                while (k < ev.size() && ev[k].first == cy) { acc += ev[k].second; ++k; }
                consider(cy, acc);
            }
            consider(ymax, acc);
        }
        return {best_obj, best_gain, best_y, best_dp};
    };

    auto best_v_slide = [&](int ay, int by, int x0, int px_prev, int px_next, int xmin, int xmax, long long rem_perim, double perim_w) -> tuple<double, int, int, long long> {
        int y_lo = min(ay, by), y_hi = max(ay, by);
        bool is_right = (ay < by); // CCW: going North -> right edge -> interior is x <= x0
        int px_lo = (ay < by) ? px_prev : px_next;
        int px_hi = (ay < by) ? px_next : px_prev;
        auto it1 = lower_bound(fish_y.begin(), fish_y.end(), y_lo, [](const Fish &f, int v){ return f.y < v; });
        auto it2 = upper_bound(fish_y.begin(), fish_y.end(), y_hi, [](int v, const Fish &f){ return v < f.y; });

        double best_obj = 0.0;
        int best_gain = 0, best_x = x0;
        long long best_dp = 0;

        auto eval_dp = [&](int xn) -> long long {
            return (llabs(xn - px_prev) - llabs(x0 - px_prev)) + (llabs(xn - px_next) - llabs(x0 - px_next));
        };

        // Sweep LEFT: xn in [xmin, x0 - 1]
        if (xmin < x0) {
            int qy1 = y_lo + (px_lo < x0 ? 1 : 0);
            int qy2 = y_hi - (px_hi < x0 ? 1 : 0);
            vector<pair<int, int>> ev;
            if (qy1 <= qy2) {
                for (auto it = it1; it != it2; ++it) {
                    if (it->y < qy1 || it->y > qy2) continue;
                    if (!is_right) { // left edge moving left expands
                        if (it->x >= xmin && it->x <= x0 - 1) ev.push_back({it->x, it->val});
                    } else { // right edge moving left shrinks
                        if (it->x >= xmin + 1 && it->x <= x0) ev.push_back({it->x - 1, -it->val});
                    }
                }
            }
            sort(ev.begin(), ev.end(), [](auto &u, auto &v){ return u.first > v.first; });
            int acc = 0;
            auto consider = [&](int xn, int g) {
                if (xn < xmin || xn >= x0) return;
                long long dp = eval_dp(xn);
                if (dp > rem_perim) return;
                double obj = (double)g - perim_w * (double)dp;
                if (obj > best_obj + 1e-9) { best_obj = obj; best_gain = g; best_x = xn; best_dp = dp; }
            };
            consider(xmin, 0);
            size_t k = 0;
            while (k < ev.size()) {
                int cx = ev[k].first;
                consider(cx + 1, acc);
                while (k < ev.size() && ev[k].first == cx) { acc += ev[k].second; ++k; }
                consider(cx, acc);
            }
            consider(xmin, acc);
        }

        // Sweep RIGHT: xn in [x0 + 1, xmax]
        if (xmax > x0) {
            int qy1 = y_lo + (px_lo > x0 ? 1 : 0);
            int qy2 = y_hi - (px_hi > x0 ? 1 : 0);
            vector<pair<int, int>> ev;
            if (qy1 <= qy2) {
                for (auto it = it1; it != it2; ++it) {
                    if (it->y < qy1 || it->y > qy2) continue;
                    if (is_right) { // right edge moving right expands
                        if (it->x >= x0 + 1 && it->x <= xmax) ev.push_back({it->x, it->val});
                    } else { // left edge moving right shrinks
                        if (it->x >= x0 && it->x <= xmax - 1) ev.push_back({it->x + 1, -it->val});
                    }
                }
            }
            sort(ev.begin(), ev.end());
            int acc = 0;
            auto consider = [&](int xn, int g) {
                if (xn <= x0 || xn > xmax) return;
                long long dp = eval_dp(xn);
                if (dp > rem_perim) return;
                double obj = (double)g - perim_w * (double)dp;
                if (obj > best_obj + 1e-9) { best_obj = obj; best_gain = g; best_x = xn; best_dp = dp; }
            };
            consider(xmax, 0);
            size_t k = 0;
            while (k < ev.size()) {
                int cx = ev[k].first;
                consider(cx - 1, acc);
                while (k < ev.size() && ev[k].first == cx) { acc += ev[k].second; ++k; }
                consider(cx, acc);
            }
            consider(xmax, acc);
        }
        return {best_obj, best_gain, best_x, best_dp};
    };

    vector<Pt> best_P = P;
    int best_sc = cur_score;

    // Alternating sweeps of exact edge sliding + notch splitting + edge collapsing
    for (int pass = 0; pass < 35 && elapsed() < deadline_sec; ++pass) {
        bool improved = false;
        double perim_w = (perim > 375000) ? 0.0015 : 0.00015;

        // 1. Exact 1-pixel slide on every edge
        int M = (int)P.size();
        for (int i = 0; i < M && elapsed() < deadline_sec; ++i) {
            Pt a = P[i], b = P[(i + 1) % M];
            Pt prev_p = P[(i - 1 + M) % M], next_p = P[(i + 2) % M];
            if (a.y == b.y) {
                auto [ymin, ymax] = safe_h_range(i, min(a.x, b.x), max(a.x, b.x), a.y, prev_p.y, next_p.y);
                if (ymin > ymax) continue;
                auto [obj, gain, yn, dp] = best_h_slide(a.x, b.x, a.y, prev_p.y, next_p.y, ymin, ymax, 400000 - perim, perim_w);
                if (yn != a.y && obj > 1e-6) {
                    P[i].y = yn; P[(i + 1) % M].y = yn;
                    perim += dp;
                    improved = true;
                }
            } else {
                auto [xmin, xmax] = safe_v_range(i, min(a.y, b.y), max(a.y, b.y), a.x, prev_p.x, next_p.x);
                if (xmin > xmax) continue;
                auto [obj, gain, xn, dp] = best_v_slide(a.y, b.y, a.x, prev_p.x, next_p.x, xmin, xmax, 400000 - perim, perim_w);
                if (xn != a.x && obj > 1e-6) {
                    P[i].x = xn; P[(i + 1) % M].x = xn;
                    perim += dp;
                    improved = true;
                }
            }
        }

        // 2. Targeted Edge-Split / Notch Insertion (+2 vertices) to carve boundary pockets
        for (int tries = 0; tries < 220 && (int)P.size() + 2 <= 1000 && elapsed() < deadline_sec; ++tries) {
            M = (int)P.size();
            int i = (int)(xorshift64(rng) % M);
            Pt a = P[i], b = P[(i + 1) % M];
            Pt prev_p = P[(i - 1 + M) % M], next_p = P[(i + 2) % M];
            if (a.y == b.y) {
                int len = abs(b.x - a.x);
                if (len < 120) continue;
                int x_lo = min(a.x, b.x), x_hi = max(a.x, b.x);
                int mid = x_lo + 40 + (int)(xorshift64(rng) % (len - 80));
                bool move_first = (xorshift64(rng) & 1);
                int sx1 = move_first ? a.x : mid;
                int sx2 = move_first ? mid : b.x;
                int sub_lo = min(sx1, sx2), sub_hi = max(sx1, sx2);
                int py1 = move_first ? prev_p.y : a.y;
                int py2 = move_first ? a.y : next_p.y;
                // Safe range for sub-segment [sub_lo, sub_hi]: check all edges except i and moving endpoint's neighbor
                int ymin = 0, ymax = 100000;
                if (move_first) {
                    if (prev_p.y < a.y) ymin = max(ymin, prev_p.y + 1); else ymax = min(ymax, prev_p.y - 1);
                } else {
                    if (next_p.y < a.y) ymin = max(ymin, next_p.y + 1); else ymax = min(ymax, next_p.y - 1);
                }
                int skip_e = move_first ? (i - 1 + M) % M : (i + 1) % M;
                bool blocked = false;
                for (int j = 0; j < M; ++j) {
                    if (j == i || j == skip_e) continue;
                    Pt c = P[j], d = P[(j + 1) % M];
                    int ex1 = min(c.x, d.x), ex2 = max(c.x, d.x);
                    if (ex2 < sub_lo || ex1 > sub_hi) continue;
                    int ey1 = min(c.y, d.y), ey2 = max(c.y, d.y);
                    if (ey2 < a.y) ymin = max(ymin, ey2 + 1);
                    else if (ey1 > a.y) ymax = min(ymax, ey1 - 1);
                    else { blocked = true; break; }
                }
                if (blocked || ymin > ymax) continue;
                auto [obj, gain, yn, dp] = best_h_slide(sx1, sx2, a.y, py1, py2, ymin, ymax, 400000 - perim, perim_w + 0.0005);
                if (yn != a.y && gain >= 2 && obj > 1.5) {
                    vector<Pt> cand;
                    cand.reserve(M + 2);
                    for (int k = 0; k < M; ++k) {
                        if (k == i) {
                            if (move_first) {
                                cand.push_back({a.x, yn});
                                cand.push_back({mid, yn});
                                cand.push_back({mid, a.y});
                            } else {
                                cand.push_back(a);
                                cand.push_back({mid, a.y});
                                cand.push_back({mid, yn});
                            }
                        } else if (k == (i + 1) % M && !move_first) {
                            cand.push_back({b.x, yn});
                        } else {
                            cand.push_back(P[k]);
                        }
                    }
                    P = move(cand);
                    perim += dp;
                    improved = true;
                }
            } else {
                int len = abs(b.y - a.y);
                if (len < 120) continue;
                int y_lo = min(a.y, b.y), y_hi = max(a.y, b.y);
                int mid = y_lo + 40 + (int)(xorshift64(rng) % (len - 80));
                bool move_first = (xorshift64(rng) & 1);
                int sy1 = move_first ? a.y : mid;
                int sy2 = move_first ? mid : b.y;
                int sub_lo = min(sy1, sy2), sub_hi = max(sy1, sy2);
                int px1 = move_first ? prev_p.x : a.x;
                int px2 = move_first ? a.x : next_p.x;
                int xmin = 0, xmax = 100000;
                if (move_first) {
                    if (prev_p.x < a.x) xmin = max(xmin, prev_p.x + 1); else xmax = min(xmax, prev_p.x - 1);
                } else {
                    if (next_p.x < a.x) xmin = max(xmin, next_p.x + 1); else xmax = min(xmax, next_p.x - 1);
                }
                int skip_e = move_first ? (i - 1 + M) % M : (i + 1) % M;
                bool blocked = false;
                for (int j = 0; j < M; ++j) {
                    if (j == i || j == skip_e) continue;
                    Pt c = P[j], d = P[(j + 1) % M];
                    int ey1 = min(c.y, d.y), ey2 = max(c.y, d.y);
                    if (ey2 < sub_lo || ey1 > sub_hi) continue;
                    int ex1 = min(c.x, d.x), ex2 = max(c.x, d.x);
                    if (ex2 < a.x) xmin = max(xmin, ex2 + 1);
                    else if (ex1 > a.x) xmax = min(xmax, ex1 - 1);
                    else { blocked = true; break; }
                }
                if (blocked || xmin > xmax) continue;
                auto [obj, gain, xn, dp] = best_v_slide(sy1, sy2, a.x, px1, px2, xmin, xmax, 400000 - perim, perim_w + 0.0005);
                if (xn != a.x && gain >= 2 && obj > 1.5) {
                    vector<Pt> cand;
                    cand.reserve(M + 2);
                    for (int k = 0; k < M; ++k) {
                        if (k == i) {
                            if (move_first) {
                                cand.push_back({xn, a.y});
                                cand.push_back({xn, mid});
                                cand.push_back({a.x, mid});
                            } else {
                                cand.push_back(a);
                                cand.push_back({a.x, mid});
                                cand.push_back({xn, mid});
                            }
                        } else if (k == (i + 1) % M && !move_first) {
                            cand.push_back({xn, b.y});
                        } else {
                            cand.push_back(P[k]);
                        }
                    }
                    P = move(cand);
                    perim += dp;
                    improved = true;
                }
            }
        }

        // Exact safety check every 3 passes
        if (pass % 3 == 2 || !improved) {
            long long vp = 0;
            int sc = exact_eval_poly(P, fish_x, vp);
            if (sc > best_sc) { best_sc = sc; best_P = P; perim = vp; }
            else if (sc < 0) { P = best_P; exact_eval_poly(P, fish_x, perim); break; }
        }
        if (!improved && pass >= 4) break;
    }

    long long vp = 0;
    int sc = exact_eval_poly(P, fish_x, vp);
    if (sc > best_sc) return P;
    return best_P;
}

static vector<int> make_uniform_axis(int cells, int shift) {
    vector<int> v;
    v.push_back(0);
    int step = 100000 / cells;
    for (int i = 1; i < cells; ++i) {
        int pos = i * step + shift;
        if (pos > v.back() && pos < 100000) v.push_back(pos);
    }
    v.push_back(100000);
    return v;
}

static vector<int> subdivide_axis(const vector<int> &a) {
    vector<int> b;
    b.reserve(a.size() * 2);
    for (size_t i = 0; i + 1 < a.size(); ++i) {
        b.push_back(a[i]);
        int mid = (a[i] + a[i + 1]) / 2;
        if (mid > a[i] && mid < a[i + 1]) b.push_back(mid);
    }
    b.push_back(a.back());
    return b;
}

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    auto t_global = chrono::steady_clock::now();
    init_lut();

    int N = 0;
    if (!(cin >> N)) return 0;
    vector<Fish> fish(2 * N);
    for (int i = 0; i < 2 * N; ++i) {
        cin >> fish[i].x >> fish[i].y;
        fish[i].val = (i < N) ? 1 : -1;
    }
    vector<Fish> fish_x = fish, fish_y = fish;
    sort(fish_x.begin(), fish_x.end(), [](const Fish &a, const Fish &b){ return a.x != b.x ? a.x < b.x : a.y < b.y; });
    sort(fish_y.begin(), fish_y.end(), [](const Fish &a, const Fish &b){ return a.y != b.y ? a.y < b.y : a.x < b.x; });

    uint64_t rng = 0x9e3779b97f4a7c15ULL ^ ((uint64_t)fish[0].x << 16) ^ fish[1].y;

    // Phase 1: Multi-resolution coarse Grid LUT SA (3 diverse grids, ~0.57s total)
    vector<pair<int, int>> cfgs = {{40, 0}, {46, 500}, {52, 0}};
    GridState best_g1;
    int best_g1_sc = -1;
    for (auto [G, sh] : cfgs) {
        GridState g;
        g.build(make_uniform_axis(G, sh), make_uniform_axis(G, sh), fish);
        g.init_best_rect();
        g.run_sa(0.19, 32.0, 0.08, rng, 920, 396000);
        if (g.score > best_g1_sc) { best_g1_sc = g.score; best_g1 = move(g); }
    }

    // Phase 2: 2x Fine Grid Subdivision (~80..104 cells/axis) + LUT SA (~0.52s)
    GridState g2;
    g2.build(subdivide_axis(best_g1.xs), subdivide_axis(best_g1.ys), fish);
    for (int r = 0; r < best_g1.H; ++r) {
        for (int c = 0; c < best_g1.W; ++c) {
            if (!best_g1.sel[r * best_g1.W + c]) continue;
            for (int dr = 0; dr < 2; ++dr)
                for (int dc = 0; dc < 2; ++dc)
                    if (2 * r + dr < g2.H && 2 * c + dc < g2.W)
                        g2.sel[(2 * r + dr) * g2.W + (2 * c + dc)] = 1;
        }
    }
    g2.recompute_stats();
    g2.run_sa(0.52, 12.0, 0.04, rng, 960, 398000);

    vector<Pt> poly_grid = g2.extract_polygon();
    long long gp = 0;
    int sc_grid = exact_eval_poly(poly_grid, fish_x, gp);

    // Phase 3: Direct 1-Pixel Continuous-Integer Polygon Edge-Sliding + Notch-Carving (~0.68s)
    vector<Pt> poly_ref = refine_polygon_exact(poly_grid, fish_x, fish_y, 1.82, t_global, rng);
    long long rp = 0;
    int sc_ref = exact_eval_poly(poly_ref, fish_x, rp);

    const vector<Pt> &ans = (sc_ref >= sc_grid && sc_ref >= 0) ? poly_ref : poly_grid;
    cout << ans.size() << "\n";
    for (const auto &p : ans) cout << p.x << " " << p.y << "\n";
    return 0;
}
