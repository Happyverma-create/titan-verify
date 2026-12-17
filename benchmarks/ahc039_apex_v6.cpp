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

static uint8_t CAN_ADD[256], CAN_REM[256];

static void init_lut() {
    for (int m = 0; m < 256; ++m) {
        int ortho = m & 0x55;
        if (ortho == 0 || ortho == 0x55) continue;
        int trans = 0;
        for (int i = 0; i < 8; ++i)
            if (((m >> i) & 1) != ((m >> ((i + 1) & 7)) & 1)) ++trans;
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

struct Dinic {
    struct Edge { int to, rev; long long cap; };
    int N;
    vector<vector<Edge>> G;
    vector<int> level, ptr;
    Dinic(int n) : N(n), G(n), level(n), ptr(n) {}
    void add_edge(int u, int v, long long cap, long long rev_cap = 0) {
        G[u].push_back({v, (int)G[v].size(), cap});
        G[v].push_back({u, (int)G[u].size() - 1, rev_cap});
    }
    bool bfs(int s, int t) {
        fill(level.begin(), level.end(), -1);
        vector<int> q; q.reserve(N);
        level[s] = 0; q.push_back(s);
        for (size_t qi = 0; qi < q.size(); ++qi) {
            int u = q[qi];
            if (level[t] >= 0 && level[u] >= level[t]) break;
            for (const auto &e : G[u]) {
                if (e.cap > 0 && level[e.to] < 0) {
                    level[e.to] = level[u] + 1;
                    q.push_back(e.to);
                }
            }
        }
        return level[t] >= 0;
    }
    long long dfs(int u, int t, long long pushed) {
        if (pushed == 0 || u == t) return pushed;
        for (int &cid = ptr[u]; cid < (int)G[u].size(); ++cid) {
            auto &e = G[u][cid];
            if (e.cap > 0 && level[e.to] == level[u] + 1) {
                long long tr = dfs(e.to, t, min(pushed, e.cap));
                if (tr > 0) {
                    e.cap -= tr;
                    G[e.to][e.rev].cap += tr;
                    return tr;
                }
            }
        }
        return 0;
    }
    vector<uint8_t> solve_cut(int s, int t) {
        while (bfs(s, t)) {
            fill(ptr.begin(), ptr.end(), 0);
            while (dfs(s, t, (long long)4e18) > 0) {}
        }
        fill(level.begin(), level.end(), -1);
        vector<int> q; q.reserve(N);
        level[s] = 0; q.push_back(s);
        for (size_t qi = 0; qi < q.size(); ++qi) {
            int u = q[qi];
            for (const auto &e : G[u]) {
                if (e.cap > 0 && level[e.to] < 0) {
                    level[e.to] = level[u] + 1;
                    q.push_back(e.to);
                }
            }
        }
        vector<uint8_t> in_s(N, 0);
        for (int i = 0; i < N; ++i) if (level[i] >= 0) in_s[i] = 1;
        return in_s;
    }
};

struct GridState {
    int W = 0, H = 0;
    vector<int> xs, ys, dx, dy, cell_val, comp_id;
    vector<uint8_t> sel, thin_col, thin_row;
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

    void rebuild_cells(const vector<Fish> &fish) {
        W = (int)xs.size() - 1; H = (int)ys.size() - 1;
        dx.resize(W); dy.resize(H);
        for (int c = 0; c < W; ++c) dx[c] = xs[c + 1] - xs[c];
        for (int r = 0; r < H; ++r) dy[r] = ys[r + 1] - ys[r];
        cell_val.assign(W * H, 0);
        for (const auto &f : fish) {
            if (f.x < xs.front() || f.x > xs.back() || f.y < ys.front() || f.y > ys.back()) continue;
            int c = (int)(upper_bound(xs.begin(), xs.end(), f.x) - xs.begin()) - 1;
            int r = (int)(upper_bound(ys.begin(), ys.end(), f.y) - ys.begin()) - 1;
            c = clamp(c, 0, W - 1); r = clamp(r, 0, H - 1);
            cell_val[r * W + c] += f.val;
        }
    }

    void build(const vector<int> &gx, const vector<int> &gy, const vector<Fish> &fish) {
        xs = gx; ys = gy;
        W = (int)xs.size() - 1; H = (int)ys.size() - 1;
        sel.assign(W * H, 0);
        comp_id.assign(W * H, 0);
        thin_col.assign(W, 0);
        thin_row.assign(H, 0);
        rebuild_cells(fish);
    }

    // Invariant-preserving 2x subdivision of all non-thin cells (keeps width-1 bridges/slits intact)
    GridState subdivide_non_thin(const vector<Fish> &fish) const {
        GridState g;
        vector<int> col_map; col_map.reserve(W * 2);
        vector<uint8_t> ntc; ntc.reserve(W * 2);
        g.xs.push_back(xs[0]);
        for (int c = 0; c < W; ++c) {
            int mid = (xs[c] + xs[c + 1]) / 2;
            if (!thin_col[c] && mid > xs[c] + 10 && mid < xs[c + 1] - 10) {
                g.xs.push_back(mid); g.xs.push_back(xs[c + 1]);
                col_map.push_back(c); col_map.push_back(c);
                ntc.push_back(0); ntc.push_back(0);
            } else {
                g.xs.push_back(xs[c + 1]);
                col_map.push_back(c);
                ntc.push_back(thin_col[c]);
            }
        }
        vector<int> row_map; row_map.reserve(H * 2);
        vector<uint8_t> ntr; ntr.reserve(H * 2);
        g.ys.push_back(ys[0]);
        for (int r = 0; r < H; ++r) {
            int mid = (ys[r] + ys[r + 1]) / 2;
            if (!thin_row[r] && mid > ys[r] + 10 && mid < ys[r + 1] - 10) {
                g.ys.push_back(mid); g.ys.push_back(ys[r + 1]);
                row_map.push_back(r); row_map.push_back(r);
                ntr.push_back(0); ntr.push_back(0);
            } else {
                g.ys.push_back(ys[r + 1]);
                row_map.push_back(r);
                ntr.push_back(thin_row[r]);
            }
        }
        g.W = (int)col_map.size();
        g.H = (int)row_map.size();
        g.thin_col = move(ntc);
        g.thin_row = move(ntr);
        g.sel.resize(g.H * g.W);
        g.comp_id.resize(g.H * g.W);
        for (int nr = 0; nr < g.H; ++nr) {
            for (int nc = 0; nc < g.W; ++nc) {
                int oid = row_map[nr] * W + col_map[nc];
                g.sel[nr * g.W + nc] = sel[oid];
                g.comp_id[nr * g.W + nc] = comp_id[oid];
            }
        }
        g.rebuild_cells(fish);
        g.recompute_stats();
        return g;
    }

    int insert_x_strip(int c, int x0, const vector<Fish> &fish) {
        if (dx[c] <= 4) { thin_col[c] = 1; return c; }
        x0 = clamp(x0, xs[c] + 1, xs[c + 1] - 2);
        vector<int> nxs; nxs.reserve(xs.size() + 2);
        for (int i = 0; i <= W; ++i) {
            nxs.push_back(xs[i]);
            if (i == c) { nxs.push_back(x0); nxs.push_back(x0 + 1); }
        }
        int nW = W + 2;
        vector<uint8_t> nsel(H * nW, 0), ntc(nW, 0);
        vector<int> ncid(H * nW, 0);
        for (int j = 0; j < W; ++j) {
            if (j < c) ntc[j] = thin_col[j];
            else if (j == c) { ntc[c] = thin_col[c]; ntc[c + 1] = 1; ntc[c + 2] = thin_col[c]; }
            else ntc[j + 2] = thin_col[j];
        }
        for (int r = 0; r < H; ++r) {
            for (int j = 0; j < W; ++j) {
                uint8_t sv = sel[r * W + j]; int cv = comp_id[r * W + j];
                if (j < c) { nsel[r * nW + j] = sv; ncid[r * nW + j] = cv; }
                else if (j == c) {
                    nsel[r * nW + c] = nsel[r * nW + c + 1] = nsel[r * nW + c + 2] = sv;
                    ncid[r * nW + c] = ncid[r * nW + c + 1] = ncid[r * nW + c + 2] = cv;
                } else { nsel[r * nW + j + 2] = sv; ncid[r * nW + j + 2] = cv; }
            }
        }
        xs = move(nxs); sel = move(nsel); comp_id = move(ncid); thin_col = move(ntc);
        rebuild_cells(fish);
        return c + 1;
    }

    int insert_y_strip(int r0, int y0, const vector<Fish> &fish) {
        if (dy[r0] <= 4) { thin_row[r0] = 1; return r0; }
        y0 = clamp(y0, ys[r0] + 1, ys[r0 + 1] - 2);
        vector<int> nys; nys.reserve(ys.size() + 2);
        for (int i = 0; i <= H; ++i) {
            nys.push_back(ys[i]);
            if (i == r0) { nys.push_back(y0); nys.push_back(y0 + 1); }
        }
        int nH = H + 2;
        vector<uint8_t> nsel(nH * W, 0), ntr(nH, 0);
        vector<int> ncid(nH * W, 0);
        for (int r = 0; r < H; ++r) {
            if (r < r0) ntr[r] = thin_row[r];
            else if (r == r0) { ntr[r0] = thin_row[r0]; ntr[r0 + 1] = 1; ntr[r0 + 2] = thin_row[r0]; }
            else ntr[r + 2] = thin_row[r];
        }
        for (int r = 0; r < H; ++r) {
            for (int c = 0; c < W; ++c) {
                uint8_t sv = sel[r * W + c]; int cv = comp_id[r * W + c];
                if (r < r0) { nsel[r * W + c] = sv; ncid[r * W + c] = cv; }
                else if (r == r0) {
                    nsel[r0 * W + c] = nsel[(r0 + 1) * W + c] = nsel[(r0 + 2) * W + c] = sv;
                    ncid[r0 * W + c] = ncid[(r0 + 1) * W + c] = ncid[(r0 + 2) * W + c] = cv;
                } else { nsel[(r + 2) * W + c] = sv; ncid[(r + 2) * W + c] = cv; }
            }
        }
        ys = move(nys); sel = move(nsel); comp_id = move(ncid); thin_row = move(ntr);
        rebuild_cells(fish);
        return r0 + 1;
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

    vector<uint8_t> exterior_mask() const {
        int PW = W + 2, PH = H + 2;
        vector<uint8_t> out(PW * PH, 0);
        vector<int> q; q.reserve(PW * PH);
        out[0] = 1; q.push_back(0);
        const int dr[4] = {-1, 1, 0, 0}, dc[4] = {0, 0, -1, 1};
        for (size_t qi = 0; qi < q.size(); ++qi) {
            int u = q[qi], pr = u / PW, pc = u % PW;
            for (int d = 0; d < 4; ++d) {
                int nr = pr + dr[d], nc = pc + dc[d];
                if (nr < 0 || nr >= PH || nc < 0 || nc >= PW) continue;
                int v = nr * PW + nc;
                if (out[v]) continue;
                if (nr >= 1 && nr <= H && nc >= 1 && nc <= W && sel[(nr - 1) * W + (nc - 1)]) continue;
                out[v] = 1; q.push_back(v);
            }
        }
        return out;
    }

    bool repair_topology() {
        vector<int> vis(W * H, 0), best_comp, comp, q;
        int best_sum = -1e9;
        const int dr[4] = {-1, 1, 0, 0}, dc[4] = {0, 0, -1, 1};
        for (int i = 0; i < W * H; ++i) {
            if (!sel[i] || vis[i]) continue;
            comp.clear(); q.clear();
            vis[i] = 1; q.push_back(i);
            int csum = 0;
            for (size_t qi = 0; qi < q.size(); ++qi) {
                int u = q[qi]; comp.push_back(u); csum += cell_val[u];
                int r = u / W, c = u % W;
                for (int d = 0; d < 4; ++d) {
                    int nr = r + dr[d], nc = c + dc[d];
                    if (nr >= 0 && nr < H && nc >= 0 && nc < W) {
                        int v = nr * W + nc;
                        if (sel[v] && !vis[v]) { vis[v] = 1; q.push_back(v); }
                    }
                }
            }
            if (csum > best_sum) { best_sum = csum; best_comp = comp; }
        }
        if (best_comp.empty()) return false;
        fill(sel.begin(), sel.end(), 0);
        for (int u : best_comp) sel[u] = 1;

        for (int it = 0; it < 64; ++it) {
            auto out = exterior_mask();
            int PW = W + 2;
            for (int r = 0; r < H; ++r)
                for (int c = 0; c < W; ++c)
                    if (!sel[r * W + c] && !out[(r + 1) * PW + (c + 1)]) sel[r * W + c] = 1;

            bool fixed_pinch = false;
            for (int r = 0; r + 1 < H; ++r) {
                for (int c = 0; c + 1 < W; ++c) {
                    int i00 = r * W + c, i01 = i00 + 1, i10 = i00 + W, i11 = i10 + 1;
                    auto pick = [&](int u, int v) {
                        if (cell_val[u] != cell_val[v]) return cell_val[u] > cell_val[v] ? u : v;
                        long long au = (long long)dx[u % W] * dy[u / W];
                        long long av = (long long)dx[v % W] * dy[v / W];
                        return au <= av ? u : v;
                    };
                    if (sel[i00] && sel[i11] && !sel[i01] && !sel[i10]) {
                        sel[pick(i01, i10)] = 1; fixed_pinch = true;
                    } else if (sel[i01] && sel[i10] && !sel[i00] && !sel[i11]) {
                        sel[pick(i00, i11)] = 1; fixed_pinch = true;
                    }
                }
            }
            if (!fixed_pinch) { recompute_stats(); return true; }
        }
        recompute_stats();
        return false;
    }

    void carve_interior_holes(const vector<Fish> &fish_x, const vector<Fish> &fish_y, double lambda_p, int max_slits = 6) {
        const int dr[4] = {-1, 1, 0, 0}, dc[4] = {0, 0, -1, 1};
        for (int sl = 0; sl < max_slits; ++sl) {
            auto out = exterior_mask();
            int PW = W + 2;
            vector<uint8_t> vis(W * H, 0);
            int best_gain = 0, best_dir = -1, best_r0 = -1, best_c0 = -1, best_r1 = -1, best_c1 = -1;
            for (int r = 0; r < H; ++r) {
                for (int c = 0; c < W; ++c) {
                    int id = r * W + c;
                    if (sel[id] || out[(r + 1) * PW + (c + 1)] || vis[id]) continue;
                    vector<int> q{id}, hcells;
                    vis[id] = 1; int hval = 0;
                    for (size_t qi = 0; qi < q.size(); ++qi) {
                        int u = q[qi]; hcells.push_back(u); hval += cell_val[u];
                        int ur = u / W, uc = u % W;
                        for (int d = 0; d < 4; ++d) {
                            int nr = ur + dr[d], nc = uc + dc[d];
                            if (nr >= 0 && nr < H && nc >= 0 && nc < W) {
                                int v = nr * W + nc;
                                if (!sel[v] && !out[(nr + 1) * PW + (nc + 1)] && !vis[v]) { vis[v] = 1; q.push_back(v); }
                            }
                        }
                    }
                    if (hval >= -12) continue;
                    int min_len = 1e9, bd = -1, sr = -1, sc = -1, er = -1, ec = -1;
                    for (int u : hcells) {
                        int ur = u / W, uc = u % W;
                        for (int d = 0; d < 4; ++d) {
                            int nr = ur + dr[d], nc = uc + dc[d], len = 0;
                            while (nr >= 0 && nr < H && nc >= 0 && nc < W) {
                                if (out[(nr + 1) * PW + (nc + 1)]) break;
                                len += (d < 2 ? dy[nr] : dx[nc]);
                                nr += dr[d]; nc += dc[d];
                            }
                            if (len < min_len) {
                                min_len = len; bd = d; sr = ur; sc = uc;
                                er = clamp(nr, 0, H - 1); ec = clamp(nc, 0, W - 1);
                            }
                        }
                    }
                    int est_gain = (-hval) - (int)llround(lambda_p * 2.0 * min_len);
                    if (est_gain > best_gain && 2 * min_len < 65000) {
                        best_gain = est_gain; best_dir = bd;
                        best_r0 = sr; best_c0 = sc; best_r1 = er; best_c1 = ec;
                    }
                }
            }
            if (best_dir == -1) break;
            if (best_dir < 2) {
                int ylo = ys[min(best_r0, best_r1)], yhi = ys[max(best_r0, best_r1) + 1];
                int best_x = (xs[best_c0] + xs[best_c0 + 1]) / 2, best_loss = 1e9;
                if (dx[best_c0] > 4) {
                    for (int k = 1; k <= 7; ++k) {
                        int cand_x = xs[best_c0] + 1 + (int)((long long)(dx[best_c0] - 3) * k / 8);
                        int loss = 0;
                        auto it = lower_bound(fish_x.begin(), fish_x.end(), cand_x, [](const Fish &f, int v){ return f.x < v; });
                        for (; it != fish_x.end() && it->x <= cand_x + 1; ++it)
                            if (it->y >= ylo && it->y <= yhi) loss += it->val;
                        if (loss < best_loss) { best_loss = loss; best_x = cand_x; }
                    }
                }
                int tc = insert_x_strip(best_c0, best_x, fish_x);
                for (int r = min(best_r0, best_r1); r <= max(best_r0, best_r1); ++r) { sel[r * W + tc] = 0; comp_id[r * W + tc] = 0; }
            } else {
                int xlo = xs[min(best_c0, best_c1)], xhi = xs[max(best_c0, best_c1) + 1];
                int best_y = (ys[best_r0] + ys[best_r0 + 1]) / 2, best_loss = 1e9;
                if (dy[best_r0] > 4) {
                    for (int k = 1; k <= 7; ++k) {
                        int cand_y = ys[best_r0] + 1 + (int)((long long)(dy[best_r0] - 3) * k / 8);
                        int loss = 0;
                        auto it = lower_bound(fish_y.begin(), fish_y.end(), cand_y, [](const Fish &f, int v){ return f.y < v; });
                        for (; it != fish_y.end() && it->y <= cand_y + 1; ++it)
                            if (it->x >= xlo && it->x <= xhi) loss += it->val;
                        if (loss < best_loss) { best_loss = loss; best_y = cand_y; }
                    }
                }
                int tr = insert_y_strip(best_r0, best_y, fish_x);
                for (int c = min(best_c0, best_c1); c <= max(best_c0, best_c1); ++c) { sel[tr * W + c] = 0; comp_id[tr * W + c] = 0; }
            }
        }
    }

    // V6: Narrow-band Exact Dinic Min-Cut on 2x subdivided (~160x160) grid (locks thin bridges/slits)
    GridState narrow_band_mincut(double lambda, int band_radius, const vector<Fish> &fish_x, const vector<Fish> &fish_y) const {
        vector<int> dist(W * H, 999);
        vector<int> q; q.reserve(W * H);
        const int dr[4] = {-1, 1, 0, 0}, dc[4] = {0, 0, -1, 1};
        for (int r = 0; r < H; ++r)
            for (int c = 0; c < W; ++c) {
                int u = r * W + c;
                if (sel[u] && (mask8(r, c) & 0x55) != 0x55) { dist[u] = 0; q.push_back(u); }
            }
        for (size_t qi = 0; qi < q.size(); ++qi) {
            int u = q[qi];
            if (dist[u] >= band_radius) continue;
            int r = u / W, c = u % W;
            for (int d = 0; d < 4; ++d) {
                int nr = r + dr[d], nc = c + dc[d];
                if (nr >= 0 && nr < H && nc >= 0 && nc < W) {
                    int v = nr * W + nc;
                    if (dist[v] > dist[u] + 1) { dist[v] = dist[u] + 1; q.push_back(v); }
                }
            }
        }
        vector<int> nid(W * H, -1);
        int cnt = 0;
        for (int r = 0; r < H; ++r)
            for (int c = 0; c < W; ++c)
                if (dist[r * W + c] <= band_radius && !thin_col[c] && !thin_row[r])
                    nid[r * W + c] = cnt++;
        if (cnt == 0) return *this;

        int SRC = cnt, SNK = cnt + 1;
        const long long SCALE = 1000, INF = (long long)1e15;
        Dinic dinic(cnt + 2);
        auto node_of = [&](int r, int c) -> int {
            if (r < 0 || r >= H || c < 0 || c >= W) return SNK;
            int id = nid[r * W + c];
            if (id >= 0) return id;
            return sel[r * W + c] ? SRC : SNK;
        };
        for (int r = 0; r < H; ++r) {
            for (int c = 0; c < W; ++c) {
                int u = nid[r * W + c];
                if (u < 0) continue;
                long long w = (long long)cell_val[r * W + c] * SCALE;
                if (w > 0) dinic.add_edge(SRC, u, w);
                else if (w < 0) dinic.add_edge(u, SNK, -w);

                long long ch = max(1LL, (long long)llround(lambda * dx[c] * SCALE));
                long long cv = max(1LL, (long long)llround(lambda * dy[r] * SCALE));
                int dn = node_of(r + 1, c);
                if (dn == SRC) dinic.add_edge(SRC, u, ch);
                else if (dn == SNK) dinic.add_edge(u, SNK, ch);
                else dinic.add_edge(u, dn, ch, ch);

                int up = node_of(r - 1, c);
                if (up == SRC) dinic.add_edge(SRC, u, ch);
                else if (up == SNK) dinic.add_edge(u, SNK, ch);

                int rt = node_of(r, c + 1);
                if (rt == SRC) dinic.add_edge(SRC, u, cv);
                else if (rt == SNK) dinic.add_edge(u, SNK, cv);
                else dinic.add_edge(u, rt, cv, cv);

                int lt = node_of(r, c - 1);
                if (lt == SRC) dinic.add_edge(SRC, u, cv);
                else if (lt == SNK) dinic.add_edge(u, SNK, cv);
            }
        }
        auto in_s = dinic.solve_cut(SRC, SNK);
        GridState g = *this;
        for (int u = 0; u < W * H; ++u)
            if (nid[u] >= 0) g.sel[u] = in_s[nid[u]];
        g.carve_interior_holes(fish_x, fish_y, lambda, 2);
        if (!g.repair_topology() || g.perim > 398500 || g.verts > 940) return *this;
        return g;
    }

    void run_sa(double duration_sec, double t_start, double t_end, uint64_t &rng,
                int max_v = 920, int max_p = 397500, double lambda_p = 0.0040) {
        auto t0 = chrono::steady_clock::now();
        vector<int> frontier;
        vector<uint8_t> in_front(W * H, 0);
        auto push_cand = [&](int r, int c) {
            if (r < 0 || r >= H || c < 0 || c >= W) return;
            if (thin_col[c] || thin_row[r]) return;
            int id = r * W + c;
            if (!in_front[id]) { in_front[id] = 1; frontier.push_back(id); }
        };
        for (int r = 0; r < H; ++r)
            for (int c = 0; c < W; ++c)
                if (sel[r * W + c] && (mask8(r, c) & 0x55) != 0x55)
                    for (int dr = -1; dr <= 1; ++dr)
                        for (int dc = -1; dc <= 1; ++dc)
                            push_cand(r + dr, c + dc);

        int best_sc = (perim <= max_p && verts <= max_v) ? score : -1e9;
        vector<uint8_t> best_sel = sel;
        double temp = t_start, log_ratio = log(t_end / t_start), frac = 0.0;
        int soft_p = max(0, max_p - 45000);
        auto penalty = [&](int p, int v, double fr) -> double {
            double pen = (p > soft_p ? lambda_p * (0.4 + 0.8 * fr) * (p - soft_p) : 0.0);
            if (p > max_p) pen += (0.02 + 0.05 * fr) * (p - max_p);
            if (v > max_v) pen += (1.5 + 3.0 * fr) * (v - max_v);
            return pen;
        };

        int iter = 0;
        while (!frontier.empty()) {
            if ((iter & 4095) == 0) {
                double el = chrono::duration<double>(chrono::steady_clock::now() - t0).count();
                if (el >= duration_sec) break;
                frac = el / duration_sec;
                temp = t_start * exp(log_ratio * frac);
            }
            ++iter;
            int idx = (int)(xorshift64(rng) % frontier.size());
            int id = frontier[idx], r = id / W, c = id % W;
            uint8_t cur = sel[id], m = mask8(r, c);
            bool ok = cur ? (sel_cnt > 1 && CAN_REM[m]) : CAN_ADD[m];
            if (!ok) {
                if ((m & 0x55) == 0 || (m & 0x55) == 0x55) {
                    in_front[id] = 0; frontier[idx] = frontier.back(); frontier.pop_back();
                }
                continue;
            }
            int sign = cur ? -1 : 1;
            int ds = sign * cell_val[id];
            int dp = ((at(r - 1, c) ? -sign : sign) + (at(r + 1, c) ? -sign : sign)) * dx[c]
                   + ((at(r, c - 1) ? -sign : sign) + (at(r, c + 1) ? -sign : sign)) * dy[r];
            int np = perim + dp;
            if (np > max_p + 24000) continue;

            int vb = corner_is_v(r, c) + corner_is_v(r, c + 1) + corner_is_v(r + 1, c) + corner_is_v(r + 1, c + 1);
            sel[id] ^= 1;
            int va = corner_is_v(r, c) + corner_is_v(r, c + 1) + corner_is_v(r + 1, c) + corner_is_v(r + 1, c + 1);
            int nv = verts + (va - vb);
            if (nv > min(996, max_v + 30)) { sel[id] ^= 1; continue; }

            double delta = (double)ds - (penalty(np, nv, frac) - penalty(perim, verts, frac));
            if (delta >= 0.0 || rand01(rng) < exp(delta / temp)) {
                score += ds; perim = np; verts = nv; sel_cnt += sign;
                if (perim <= max_p && verts <= max_v && score > best_sc) { best_sc = score; best_sel = sel; }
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
                if (!at(r - 1, c)) { int u = vid(r, c);         nxt[u] = vid(r, c + 1);     if (start == -1) start = u; }
                if (!at(r, c + 1)) { int u = vid(r, c + 1);     nxt[u] = vid(r + 1, c + 1); if (start == -1) start = u; }
                if (!at(r + 1, c)) { int u = vid(r + 1, c + 1); nxt[u] = vid(r + 1, c);     if (start == -1) start = u; }
                if (!at(r, c - 1)) { int u = vid(r + 1, c);     nxt[u] = vid(r, c);         if (start == -1) start = u; }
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

static GridState solve_mincut_and_connect(const GridState &base, double lambda,
                                          const vector<Fish> &fish_x, const vector<Fish> &fish_y) {
    int W = base.W, H = base.H, N = W * H;
    int SRC = N, SNK = N + 1;
    const long long SCALE = 1000;
    Dinic dinic(N + 2);
    for (int r = 0; r < H; ++r) {
        for (int c = 0; c < W; ++c) {
            int u = r * W + c;
            long long w = (long long)base.cell_val[u] * SCALE;
            if (w > 0) dinic.add_edge(SRC, u, w);
            else if (w < 0) dinic.add_edge(u, SNK, -w);

            long long ch = max(1LL, (long long)llround(lambda * base.dx[c] * SCALE));
            long long cv = max(1LL, (long long)llround(lambda * base.dy[r] * SCALE));
            if (r + 1 < H) dinic.add_edge(u, u + W, ch, ch);
            else dinic.add_edge(u, SNK, ch);
            if (r == 0) dinic.add_edge(u, SNK, ch);

            if (c + 1 < W) dinic.add_edge(u, u + 1, cv, cv);
            else dinic.add_edge(u, SNK, cv);
            if (c == 0) dinic.add_edge(u, SNK, cv);
        }
    }
    auto in_s = dinic.solve_cut(SRC, SNK);
    GridState g = base;
    for (int u = 0; u < N; ++u) g.sel[u] = in_s[u];

    vector<int> vis(N, 0);
    struct CompInfo { int id, sum; };
    vector<CompInfo> comps;
    const int dr[4] = {-1, 1, 0, 0}, dc[4] = {0, 0, -1, 1};
    int next_cid = 2;
    for (int i = 0; i < N; ++i) {
        if (!g.sel[i] || vis[i]) continue;
        vector<int> q{i};
        vis[i] = 1; int sum = 0;
        for (size_t qi = 0; qi < q.size(); ++qi) {
            int u = q[qi]; sum += g.cell_val[u];
            int r = u / W, c = u % W;
            for (int d = 0; d < 4; ++d) {
                int nr = r + dr[d], nc = c + dc[d];
                if (nr >= 0 && nr < H && nc >= 0 && nc < W) {
                    int v = nr * W + nc;
                    if (g.sel[v] && !vis[v]) { vis[v] = 1; q.push_back(v); }
                }
            }
        }
        if (sum > 0) {
            for (int u : q) g.comp_id[u] = next_cid;
            comps.push_back({next_cid, sum});
            ++next_cid;
        }
    }
    if (comps.empty()) return g;
    sort(comps.begin(), comps.end(), [](const CompInfo &a, const CompInfo &b){ return a.sum > b.sum; });

    int main_orig = comps[0].id;
    for (int &cid : g.comp_id) if (cid == main_orig) cid = 1;
    for (int u = 0; u < g.W * g.H; ++u) g.sel[u] = (g.comp_id[u] == 1);

    auto eval_candidate_state = [&](GridState trial) -> tuple<bool, int, int, GridState> {
        trial.carve_interior_holes(fish_x, fish_y, lambda, 4);
        bool ok = trial.repair_topology();
        if (!ok || trial.perim > 398000 || trial.verts > 960) return {false, -1, 0, move(trial)};
        return {true, trial.score, trial.perim, move(trial)};
    };

    auto [base_ok, cur_sc, cur_perim, best_final] = eval_candidate_state(g);
    if (!base_ok) cur_sc = -1;

    vector<int> pending;
    for (size_t i = 1; i < min(comps.size(), (size_t)18); ++i) pending.push_back(comps[i].id);

    auto pick_best_x = [&](int col, int ylo, int yhi) -> int {
        int bx = (g.xs[col] + g.xs[col + 1]) / 2;
        if (g.dx[col] <= 4) return bx;
        int best_v = -1e9;
        for (int k = 1; k <= 7; ++k) {
            int cx = g.xs[col] + 1 + (int)((long long)(g.dx[col] - 3) * k / 8);
            int val = 0;
            auto it = lower_bound(fish_x.begin(), fish_x.end(), cx, [](const Fish &f, int v){ return f.x < v; });
            for (; it != fish_x.end() && it->x <= cx + 1; ++it)
                if (it->y >= ylo && it->y <= yhi) val += it->val;
            if (val > best_v) { best_v = val; bx = cx; }
        }
        return bx;
    };
    auto pick_best_y = [&](int row, int xlo, int xhi) -> int {
        int by = (g.ys[row] + g.ys[row + 1]) / 2;
        if (g.dy[row] <= 4) return by;
        int best_v = -1e9;
        for (int k = 1; k <= 7; ++k) {
            int cy = g.ys[row] + 1 + (int)((long long)(g.dy[row] - 3) * k / 8);
            int val = 0;
            auto it = lower_bound(fish_y.begin(), fish_y.end(), cy, [](const Fish &f, int v){ return f.y < v; });
            for (; it != fish_y.end() && it->y <= cy + 1; ++it)
                if (it->x >= xlo && it->x <= xhi) val += it->val;
            if (val > best_v) { best_v = val; by = cy; }
        }
        return by;
    };

    for (int step = 0; step < (int)pending.size(); ++step) {
        vector<pair<int, int>> main_b;
        for (int r = 0; r < g.H; ++r)
            for (int c = 0; c < g.W; ++c)
                if (g.comp_id[r * g.W + c] == 1) {
                    bool bnd = (r == 0 || r + 1 == g.H || c == 0 || c + 1 == g.W ||
                                g.comp_id[(r - 1) * g.W + c] != 1 || g.comp_id[(r + 1) * g.W + c] != 1 ||
                                g.comp_id[r * g.W + c - 1] != 1 || g.comp_id[r * g.W + c + 1] != 1);
                    if (bnd) main_b.push_back({r, c});
                }
        if (main_b.empty()) break;
        if (main_b.size() > 260) {
            vector<pair<int, int>> sub;
            int st = max(1, (int)main_b.size() / 220);
            for (size_t i = 0; i < main_b.size(); i += st) sub.push_back(main_b[i]);
            main_b = move(sub);
        }

        int best_idx = -1, bra = 0, bca = 0, brb = 0, bcb = 0;
        double best_ratio = -1e18;
        for (int pi = 0; pi < (int)pending.size(); ++pi) {
            int tid = pending[pi];
            if (tid < 0) continue;
            vector<pair<int, int>> tb;
            int tsum = 0;
            for (int r = 0; r < g.H; ++r)
                for (int c = 0; c < g.W; ++c)
                    if (g.comp_id[r * g.W + c] == tid) {
                        tsum += g.cell_val[r * g.W + c];
                        bool bnd = (r == 0 || r + 1 == g.H || c == 0 || c + 1 == g.W ||
                                    g.comp_id[(r - 1) * g.W + c] != tid || g.comp_id[(r + 1) * g.W + c] != tid ||
                                    g.comp_id[r * g.W + c - 1] != tid || g.comp_id[r * g.W + c + 1] != tid);
                        if (bnd) tb.push_back({r, c});
                    }
            if (tb.empty()) { pending[pi] = -1; continue; }
            if (tb.size() > 140) {
                vector<pair<int, int>> sub;
                int st = max(1, (int)tb.size() / 120);
                for (size_t i = 0; i < tb.size(); i += st) sub.push_back(tb[i]);
                tb = move(sub);
            }
            int min_d = 1e9, ra = 0, ca = 0, rb = 0, cb = 0;
            for (auto [r1, c1] : main_b) {
                int x1 = (g.xs[c1] + g.xs[c1 + 1]) / 2, y1 = (g.ys[r1] + g.ys[r1 + 1]) / 2;
                for (auto [r2, c2] : tb) {
                    int d = abs(x1 - (g.xs[c2] + g.xs[c2 + 1]) / 2) + abs(y1 - (g.ys[r2] + g.ys[r2 + 1]) / 2);
                    if (d < min_d) { min_d = d; ra = r1; ca = c1; rb = r2; cb = c2; }
                }
            }
            double ratio = (double)tsum / (double)(2 * min_d + 2000);
            if (ratio > best_ratio) { best_ratio = ratio; best_idx = pi; bra = ra; bca = ca; brb = rb; bcb = cb; }
        }
        if (best_idx == -1) break;
        int tid = pending[best_idx];
        pending[best_idx] = -1;

        bool merged_ok = false;
        int best_try_sc = cur_sc;
        GridState best_try_g, best_try_fin;

        for (int orient = 0; orient < 2; ++orient) {
            if (orient == 1 && (bra == brb || bca == bcb)) break;
            GridState cand = g;
            int ra = bra, ca = bca, rb = brb, cb = bcb;
            int ylo = cand.ys[min(ra, rb)], yhi = cand.ys[max(ra, rb) + 1];
            int xlo = cand.xs[min(ca, cb)], xhi = cand.xs[max(ca, cb) + 1];

            if (orient == 0) {
                int prevW = cand.W;
                int tc = cand.insert_x_strip(ca, pick_best_x(ca, ylo, yhi), fish_x);
                if (cand.W > prevW) {
                    if (cb > ca) cb += 2;
                    else if (cb == ca) cb = tc;
                    ca = tc;
                }
                if (ca != cb) {
                    int prevH = cand.H;
                    int tr = cand.insert_y_strip(rb, pick_best_y(rb, xlo, xhi), fish_x);
                    if (cand.H > prevH) {
                        if (ra > rb) ra += 2;
                        else if (ra == rb) ra = tr;
                        rb = tr;
                    }
                }
                for (int r = min(ra, rb); r <= max(ra, rb); ++r) cand.comp_id[r * cand.W + ca] = 1;
                for (int c = min(ca, cb); c <= max(ca, cb); ++c) cand.comp_id[rb * cand.W + c] = 1;
            } else {
                int prevH = cand.H;
                int tr = cand.insert_y_strip(ra, pick_best_y(ra, xlo, xhi), fish_x);
                if (cand.H > prevH) {
                    if (rb > ra) rb += 2;
                    else if (rb == ra) rb = tr;
                    ra = tr;
                }
                int prevW = cand.W;
                int tc = cand.insert_x_strip(cb, pick_best_x(cb, ylo, yhi), fish_x);
                if (cand.W > prevW) {
                    if (ca > cb) ca += 2;
                    else if (ca == cb) ca = tc;
                    cb = tc;
                }
                for (int c = min(ca, cb); c <= max(ca, cb); ++c) cand.comp_id[ra * cand.W + c] = 1;
                for (int r = min(ra, rb); r <= max(ra, rb); ++r) cand.comp_id[r * cand.W + cb] = 1;
            }
            for (int &cid : cand.comp_id) if (cid == tid) cid = 1;
            for (int u = 0; u < cand.W * cand.H; ++u) cand.sel[u] = (cand.comp_id[u] == 1);

            auto [ok, nsc, np, nfin] = eval_candidate_state(cand);
            if (ok && nsc > best_try_sc) {
                best_try_sc = nsc; best_try_g = move(cand); best_try_fin = move(nfin); merged_ok = true;
            }
        }
        if (merged_ok) {
            cur_sc = best_try_sc; g = move(best_try_g); best_final = move(best_try_fin);
        }
    }
    return best_final;
}

static bool seg_hit(Pt a, Pt b, Pt c, Pt d) {
    bool ah = (a.y == b.y), ch = (c.y == d.y);
    if (ah && ch) return a.y == c.y && max(min(a.x, b.x), min(c.x, d.x)) <= min(max(a.x, b.x), max(c.x, d.x));
    if (!ah && !ch) return a.x == c.x && max(min(a.y, b.y), min(c.y, d.y)) <= min(max(a.y, b.y), max(c.y, d.y));
    if (!ah && ch) { swap(a, c); swap(b, d); }
    return min(a.x, b.x) <= c.x && c.x <= max(a.x, b.x) && min(c.y, d.y) <= a.y && a.y <= max(c.y, d.y);
}

static vector<Pt> simplify_poly(vector<Pt> P) {
    bool ch = true;
    while (ch && P.size() >= 4) {
        ch = false;
        vector<Pt> Q; Q.reserve(P.size());
        for (size_t i = 0; i < P.size(); ++i) {
            if (!Q.empty() && Q.back().x == P[i].x && Q.back().y == P[i].y) { ch = true; continue; }
            Q.push_back(P[i]);
        }
        while (Q.size() >= 2 && Q.front().x == Q.back().x && Q.front().y == Q.back().y) { Q.pop_back(); ch = true; }
        if (Q.size() < 4) return Q;
        vector<Pt> R; R.reserve(Q.size());
        int M = (int)Q.size();
        for (int i = 0; i < M; ++i) {
            Pt a = Q[(i - 1 + M) % M], b = Q[i], c = Q[(i + 1) % M];
            if ((a.x == b.x && b.x == c.x) || (a.y == b.y && b.y == c.y)) { ch = true; continue; }
            R.push_back(b);
        }
        P = move(R);
    }
    return P;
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
    for (int i = 0; i < M; ++i)
        for (int j = i + 2; j < M; ++j)
            if (!(i == 0 && j == M - 1) && seg_hit(P[i], P[(i + 1) % M], P[j], P[(j + 1) % M])) return -1;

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

// Phase 3 V4: Zero-Perimeter Monotone Corner Staircase Splitting (+2 verts, dP=0)
// + Exact 1-Pixel Edge Sliding + Fast U-Collapse + Fish-Targeted U-Notch Carving up to 1.85s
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
            if (max(c.x, d.x) < x_lo || min(c.x, d.x) > x_hi) continue;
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
            if (max(c.y, d.y) < y_lo || min(c.y, d.y) > y_hi) continue;
            int ex1 = min(c.x, d.x), ex2 = max(c.x, d.x);
            if (ex2 < x0) xmin = max(xmin, ex2 + 1);
            else if (ex1 > x0) xmax = min(xmax, ex1 - 1);
            else return {1, 0};
        }
        return {xmin, xmax};
    };

    auto best_h_slide = [&](int ax, int bx, int y0, int py_prev, int py_next, int ymin, int ymax, long long rem_perim, double perim_w) -> tuple<double, int, int, long long> {
        int x_lo = min(ax, bx), x_hi = max(ax, bx);
        bool is_bottom = (ax < bx);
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
        if (ymin < y0) {
            int qx1 = x_lo + (is_bottom ? (py_lo < y0 ? 1 : 0) : (py_lo >= y0 ? 1 : 0));
            int qx2 = x_hi - (is_bottom ? (py_hi < y0 ? 1 : 0) : (py_hi >= y0 ? 1 : 0));
            vector<pair<int, int>> ev;
            if (qx1 <= qx2) {
                for (auto it = it1; it != it2; ++it) {
                    if (it->x < qx1 || it->x > qx2) continue;
                    if (is_bottom) { if (it->y >= ymin && it->y <= y0 - 1) ev.push_back({it->y, it->val}); }
                    else { if (it->y >= ymin + 1 && it->y <= y0) ev.push_back({it->y - 1, -it->val}); }
                }
            }
            sort(ev.begin(), ev.end(), [](auto &u, auto &v){ return u.first > v.first; });
            int acc = 0;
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
        if (ymax > y0) {
            int qx1 = x_lo + (!is_bottom ? (py_lo > y0 ? 1 : 0) : (py_lo <= y0 ? 1 : 0));
            int qx2 = x_hi - (!is_bottom ? (py_hi > y0 ? 1 : 0) : (py_hi <= y0 ? 1 : 0));
            vector<pair<int, int>> ev;
            if (qx1 <= qx2) {
                for (auto it = it1; it != it2; ++it) {
                    if (it->x < qx1 || it->x > qx2) continue;
                    if (!is_bottom) { if (it->y >= y0 + 1 && it->y <= ymax) ev.push_back({it->y, it->val}); }
                    else { if (it->y >= y0 && it->y <= ymax - 1) ev.push_back({it->y + 1, -it->val}); }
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
        bool is_right = (ay < by);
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
        if (xmin < x0) {
            int qy1 = y_lo + (!is_right ? (px_lo < x0 ? 1 : 0) : (px_lo >= x0 ? 1 : 0));
            int qy2 = y_hi - (!is_right ? (px_hi < x0 ? 1 : 0) : (px_hi >= x0 ? 1 : 0));
            vector<pair<int, int>> ev;
            if (qy1 <= qy2) {
                for (auto it = it1; it != it2; ++it) {
                    if (it->y < qy1 || it->y > qy2) continue;
                    if (!is_right) { if (it->x >= xmin && it->x <= x0 - 1) ev.push_back({it->x, it->val}); }
                    else { if (it->x >= xmin + 1 && it->x <= x0) ev.push_back({it->x - 1, -it->val}); }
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
        if (xmax > x0) {
            int qy1 = y_lo + (is_right ? (px_lo > x0 ? 1 : 0) : (px_lo <= x0 ? 1 : 0));
            int qy2 = y_hi - (is_right ? (px_hi > x0 ? 1 : 0) : (px_hi <= x0 ? 1 : 0));
            vector<pair<int, int>> ev;
            if (qy1 <= qy2) {
                for (auto it = it1; it != it2; ++it) {
                    if (it->y < qy1 || it->y > qy2) continue;
                    if (is_right) { if (it->x >= x0 + 1 && it->x <= xmax) ev.push_back({it->x, it->val}); }
                    else { if (it->x >= x0 && it->x <= xmax - 1) ev.push_back({it->x + 1, -it->val}); }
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
    double t_start = elapsed();

    for (int pass = 0; elapsed() < deadline_sec; ++pass) {
        double el = elapsed();
        double frac = clamp((el - t_start) / max(0.05, deadline_sec - t_start), 0.0, 1.0);
        double temp = 2.6 * pow(0.02, frac); // Phase-3 SA temperature allowing perimeter-reclaiming retreats
        double perim_w = (perim > 393000) ? 0.0070 : (perim > 376000 ? 0.0032 : 0.0006);
        if (pass % 4 == 3) perim_w = 0.00005;

        // 1. Exact 1-pixel slide on every edge
        int M = (int)P.size();
        for (int i = 0; i < M && elapsed() < deadline_sec; ++i) {
            Pt a = P[i], b = P[(i + 1) % M], prev_p = P[(i - 1 + M) % M], next_p = P[(i + 2) % M];
            if (a.y == b.y) {
                auto [ymin, ymax] = safe_h_range(i, min(a.x, b.x), max(a.x, b.x), a.y, prev_p.y, next_p.y);
                if (ymin > ymax) continue;
                auto [obj, gain, yn, dp] = best_h_slide(a.x, b.x, a.y, prev_p.y, next_p.y, ymin, ymax, 400000 - perim, perim_w);
                if (yn != a.y && obj > 1e-6) { P[i].y = yn; P[(i + 1) % M].y = yn; perim += dp; }
            } else {
                auto [xmin, xmax] = safe_v_range(i, min(a.y, b.y), max(a.y, b.y), a.x, prev_p.x, next_p.x);
                if (xmin > xmax) continue;
                auto [obj, gain, xn, dp] = best_v_slide(a.y, b.y, a.x, prev_p.x, next_p.x, xmin, xmax, 400000 - perim, perim_w);
                if (xn != a.x && obj > 1e-6) { P[i].x = xn; P[(i + 1) % M].x = xn; perim += dp; }
            }
        }

        // 2. ZERO-PERIMETER Monotone Corner Staircase Splitting (+2 verts, dP == 0!)
        // Turns blocky 90-degree corners into curved contours using idle vertices at ZERO perimeter cost!
        for (int tries = 0; tries < 240 && (int)P.size() + 2 <= 980 && elapsed() < deadline_sec; ++tries) {
            M = (int)P.size();
            int i = (int)(xorshift64(rng) % M);
            Pt A = P[(i - 1 + M) % M], B = P[i], C = P[(i + 1) % M];
            int xlo = min(A.x, C.x), xhi = max(A.x, C.x);
            int ylo = min(A.y, C.y), yhi = max(A.y, C.y);
            if (xhi - xlo < 40 || yhi - ylo < 40) continue;

            // Check no other polygon edge enters [xlo, xhi] x [ylo, yhi] -> guarantees zero self-intersection!
            int e_prev = (i - 1 + M) % M, e_curr = i;
            bool clear_box = true;
            for (int j = 0; j < M; ++j) {
                if (j == e_prev || j == e_curr) continue;
                Pt u = P[j], v = P[(j + 1) % M];
                if (max(u.x, v.x) >= xlo && min(u.x, v.x) <= xhi &&
                    max(u.y, v.y) >= ylo && min(u.y, v.y) <= yhi) {
                    clear_box = false; break;
                }
            }
            if (!clear_box) continue;

            // Pick a fish inside the corner box to snap the staircase step around, or random interior split
            auto it1 = lower_bound(fish_x.begin(), fish_x.end(), xlo + 1, [](const Fish &f, int v){ return f.x < v; });
            auto it2 = upper_bound(fish_x.begin(), fish_x.end(), xhi - 1, [](int v, const Fish &f){ return v < f.x; });
            vector<Pt> box_fish;
            for (auto it = it1; it != it2; ++it)
                if (it->y > ylo && it->y < yhi) box_fish.push_back({it->x, it->y});

            int xm, ym;
            if (!box_fish.empty() && (xorshift64(rng) % 4 != 0)) {
                Pt bf = box_fish[xorshift64(rng) % box_fish.size()];
                int sx = (B.x > A.x || B.x > C.x) ? -1 : 1; // direction away from B
                int sy = (B.y > A.y || B.y > C.y) ? -1 : 1;
                xm = clamp(bf.x + sx * (int)(xorshift64(rng) % 2), xlo + 1, xhi - 1);
                ym = clamp(bf.y + sy * (int)(xorshift64(rng) % 2), ylo + 1, yhi - 1);
            } else {
                xm = xlo + 1 + (int)(xorshift64(rng) % (xhi - xlo - 1));
                ym = ylo + 1 + (int)(xorshift64(rng) % (yhi - ylo - 1));
            }
            if (xm <= xlo || xm >= xhi || ym <= ylo || ym >= yhi) continue;

            // Sub-rectangle flipped is [rx1, rx2] x [ry1, ry2] between (xm, ym) and B
            int rx1 = min(xm, B.x), rx2 = max(xm, B.x);
            int ry1 = min(ym, B.y), ry2 = max(ym, B.y);
            // Determine whether B is convex (carving out shrinks) or reflex (filling in expands) via CCW cross product
            long long cross = (long long)(B.x - A.x) * (C.y - B.y) - (long long)(B.y - A.y) * (C.x - B.x);
            bool is_convex = (cross > 0);

            int sub_val = 0;
            auto sit1 = lower_bound(fish_x.begin(), fish_x.end(), rx1, [](const Fish &f, int v){ return f.x < v; });
            auto sit2 = upper_bound(fish_x.begin(), fish_x.end(), rx2, [](int v, const Fish &f){ return v < f.x; });
            for (auto it = sit1; it != sit2; ++it) {
                if (it->y < ry1 || it->y > ry2) continue;
                // Points on the new boundary (x == xm or y == ym) remain inside in BOTH cases!
                if (it->x == xm || it->y == ym) continue;
                sub_val += it->val;
            }
            int ds = is_convex ? -sub_val : sub_val; // dP == 0!
            if (ds > 0 || (ds == 0 && (xorshift64(rng) & 3) == 0 && (int)P.size() < 650)) {
                Pt B1, B2{xm, ym}, B3;
                if (A.y == B.y) { B1 = {xm, A.y}; B3 = {C.x, ym}; }
                else            { B1 = {A.x, ym}; B3 = {xm, C.y}; }
                vector<Pt> cand; cand.reserve(M + 2);
                for (int k = 0; k < M; ++k) {
                    if (k == i) { cand.push_back(B1); cand.push_back(B2); cand.push_back(B3); }
                    else cand.push_back(P[k]);
                }
                P = move(cand);
                cur_score += ds;
            }
        }

        // 3. Fast-Filtered U-Collapse with Phase-3 SA acceptance (reclaims perimeter from low-yield bumps)
        if ((perim > 330000 || (int)P.size() > 750) && (int)P.size() >= 6) {
            for (int i = 0; i < (int)P.size() && (int)P.size() >= 6 && elapsed() < deadline_sec; ++i) {
                M = (int)P.size();
                Pt a = P[i], b = P[(i + 1) % M], prev_p = P[(i - 1 + M) % M], next_p = P[(i + 2) % M];
                if (a.y == b.y) {
                    if (!((prev_p.y < a.y && next_p.y < a.y) || (prev_p.y > a.y && next_p.y > a.y))) continue;
                    int ty = (prev_p.y < a.y) ? max(prev_p.y, next_p.y) : min(prev_p.y, next_p.y);
                    long long saved_p = 2LL * llabs(a.y - ty);
                    if (saved_p < 200) continue;
                    int xlo = min(a.x, b.x), xhi = max(a.x, b.x), ylo = min(a.y, ty), yhi = max(a.y, ty);
                    bool shrink = ((a.x < b.x) == (ty > a.y));
                    int est_sum = 0;
                    auto it1 = lower_bound(fish_x.begin(), fish_x.end(), xlo, [](const Fish &f, int v){ return f.x < v; });
                    auto it2 = upper_bound(fish_x.begin(), fish_x.end(), xhi, [](int v, const Fish &f){ return v < f.x; });
                    for (auto it = it1; it != it2; ++it)
                        if (it->y >= ylo && it->y <= yhi) est_sum += it->val;
                    int est_delta = shrink ? -est_sum : est_sum;
                    double est_obj_delta = (double)est_delta + perim_w * (double)saved_p;
                    if (est_obj_delta <= -2.0 * temp) continue;

                    vector<Pt> cand = P;
                    cand[i].y = ty; cand[(i + 1) % M].y = ty;
                    cand = simplify_poly(move(cand));
                    long long cp = 0; int csc = exact_eval_poly(cand, fish_x, cp);
                    if (csc >= 0) {
                        double d_obj = ((double)csc - perim_w * cp) - ((double)cur_score - perim_w * perim);
                        if (d_obj > 0.1 || rand01(rng) < exp(d_obj / temp)) {
                            P = move(cand); cur_score = csc; perim = cp;
                            if (csc > best_sc) { best_sc = csc; best_P = P; }
                            --i;
                        }
                    }
                } else {
                    if (!((prev_p.x < a.x && next_p.x < a.x) || (prev_p.x > a.x && next_p.x > a.x))) continue;
                    int tx = (prev_p.x < a.x) ? max(prev_p.x, next_p.x) : min(prev_p.x, next_p.x);
                    long long saved_p = 2LL * llabs(a.x - tx);
                    if (saved_p < 200) continue;
                    int ylo = min(a.y, b.y), yhi = max(a.y, b.y), xlo = min(a.x, tx), xhi = max(a.x, tx);
                    bool shrink = ((a.y < b.y) == (tx < a.x));
                    int est_sum = 0;
                    auto it1 = lower_bound(fish_y.begin(), fish_y.end(), ylo, [](const Fish &f, int v){ return f.y < v; });
                    auto it2 = upper_bound(fish_y.begin(), fish_y.end(), yhi, [](int v, const Fish &f){ return v < f.y; });
                    for (auto it = it1; it != it2; ++it)
                        if (it->x >= xlo && it->x <= xhi) est_sum += it->val;
                    int est_delta = shrink ? -est_sum : est_sum;
                    double est_obj_delta = (double)est_delta + perim_w * (double)saved_p;
                    if (est_obj_delta <= -2.0 * temp) continue;

                    vector<Pt> cand = P;
                    cand[i].x = tx; cand[(i + 1) % M].x = tx;
                    cand = simplify_poly(move(cand));
                    long long cp = 0; int csc = exact_eval_poly(cand, fish_x, cp);
                    if (csc >= 0) {
                        double d_obj = ((double)csc - perim_w * cp) - ((double)cur_score - perim_w * perim);
                        if (d_obj > 0.1 || rand01(rng) < exp(d_obj / temp)) {
                            P = move(cand); cur_score = csc; perim = cp;
                            if (csc > best_sc) { best_sc = csc; best_P = P; }
                            --i;
                        }
                    }
                }
            }
        }

        // 4. Fish-Targeted U-Notch Carving (+4 vertices)
        for (int tries = 0; tries < 200 && (int)P.size() + 4 <= 996 && elapsed() < deadline_sec; ++tries) {
            M = (int)P.size();
            int i = (int)(xorshift64(rng) % M);
            Pt a = P[i], b = P[(i + 1) % M];
            if (a.y == b.y) {
                int x_lo = min(a.x, b.x), x_hi = max(a.x, b.x);
                if (x_hi - x_lo < 60) continue;
                bool is_bot = (a.x < b.x);
                auto it1 = lower_bound(fish_x.begin(), fish_x.end(), x_lo + 2, [](const Fish &f, int v){ return f.x < v; });
                auto it2 = upper_bound(fish_x.begin(), fish_x.end(), x_hi - 2, [](int v, const Fish &f){ return v < f.x; });
                vector<int> targets;
                for (auto it = it1; it != it2; ++it) {
                    int dyf = it->y - a.y;
                    if (abs(dyf) > 4500 || dyf == 0) continue;
                    bool outside = is_bot ? (dyf < 0) : (dyf > 0);
                    if ((outside && it->val > 0) || (!outside && it->val < 0)) targets.push_back(it->x);
                }
                if (targets.empty()) continue;
                int t1 = targets[xorshift64(rng) % targets.size()];
                int t2 = (targets.size() > 1 && (xorshift64(rng) & 1)) ? targets[xorshift64(rng) % targets.size()] : t1;
                int pad = (int)(xorshift64(rng) % 160);
                int m_lo = max(x_lo + 1, min(t1, t2) - pad);
                int m_hi = min(x_hi - 1, max(t1, t2) + pad);
                if (m_hi - m_lo < 2) continue;

                int ymin = 0, ymax = 100000;
                bool blocked = false;
                for (int j = 0; j < M; ++j) {
                    if (j == i) continue;
                    Pt c = P[j], d = P[(j + 1) % M];
                    if (max(c.x, d.x) < m_lo || min(c.x, d.x) > m_hi) continue;
                    int ey1 = min(c.y, d.y), ey2 = max(c.y, d.y);
                    if (ey2 < a.y) ymin = max(ymin, ey2 + 1);
                    else if (ey1 > a.y) ymax = min(ymax, ey1 - 1);
                    else { blocked = true; break; }
                }
                if (blocked || ymin > ymax) continue;
                int s1 = is_bot ? m_lo : m_hi, s2 = is_bot ? m_hi : m_lo;
                auto [obj, gain, yn, dp] = best_h_slide(s1, s2, a.y, a.y, a.y, ymin, ymax, 400000 - perim, perim_w + 0.0004);
                if (yn != a.y && gain >= 2 && obj > 1.0) {
                    vector<Pt> cand; cand.reserve(M + 4);
                    for (int k = 0; k < M; ++k) {
                        cand.push_back(P[k]);
                        if (k == i) {
                            cand.push_back({s1, a.y}); cand.push_back({s1, yn});
                            cand.push_back({s2, yn});  cand.push_back({s2, a.y});
                        }
                    }
                    P = move(cand); perim += dp;
                }
            } else {
                int y_lo = min(a.y, b.y), y_hi = max(a.y, b.y);
                if (y_hi - y_lo < 60) continue;
                bool is_right = (a.y < b.y);
                auto it1 = lower_bound(fish_y.begin(), fish_y.end(), y_lo + 2, [](const Fish &f, int v){ return f.y < v; });
                auto it2 = upper_bound(fish_y.begin(), fish_y.end(), y_hi - 2, [](int v, const Fish &f){ return v < f.y; });
                vector<int> targets;
                for (auto it = it1; it != it2; ++it) {
                    int dxf = it->x - a.x;
                    if (abs(dxf) > 4500 || dxf == 0) continue;
                    bool outside = is_right ? (dxf > 0) : (dxf < 0);
                    if ((outside && it->val > 0) || (!outside && it->val < 0)) targets.push_back(it->y);
                }
                if (targets.empty()) continue;
                int t1 = targets[xorshift64(rng) % targets.size()];
                int t2 = (targets.size() > 1 && (xorshift64(rng) & 1)) ? targets[xorshift64(rng) % targets.size()] : t1;
                int pad = (int)(xorshift64(rng) % 160);
                int m_lo = max(y_lo + 1, min(t1, t2) - pad);
                int m_hi = min(y_hi - 1, max(t1, t2) + pad);
                if (m_hi - m_lo < 2) continue;

                int xmin = 0, xmax = 100000;
                bool blocked = false;
                for (int j = 0; j < M; ++j) {
                    if (j == i) continue;
                    Pt c = P[j], d = P[(j + 1) % M];
                    if (max(c.y, d.y) < m_lo || min(c.y, d.y) > m_hi) continue;
                    int ex1 = min(c.x, d.x), ex2 = max(c.x, d.x);
                    if (ex2 < a.x) xmin = max(xmin, ex2 + 1);
                    else if (ex1 > a.x) xmax = min(xmax, ex1 - 1);
                    else { blocked = true; break; }
                }
                if (blocked || xmin > xmax) continue;
                int s1 = is_right ? m_lo : m_hi, s2 = is_right ? m_hi : m_lo;
                auto [obj, gain, xn, dp] = best_v_slide(s1, s2, a.x, a.x, a.x, xmin, xmax, 400000 - perim, perim_w + 0.0004);
                if (xn != a.x && gain >= 2 && obj > 1.0) {
                    vector<Pt> cand; cand.reserve(M + 4);
                    for (int k = 0; k < M; ++k) {
                        cand.push_back(P[k]);
                        if (k == i) {
                            cand.push_back({a.x, s1}); cand.push_back({xn, s1});
                            cand.push_back({xn, s2});  cand.push_back({a.x, s2});
                        }
                    }
                    P = move(cand); perim += dp;
                }
            }
        }

        if (pass % 2 == 1) {
            long long vp = 0;
            int sc = exact_eval_poly(P, fish_x, vp);
            if (sc >= 0) {
                cur_score = sc; perim = vp;
                if (sc > best_sc) { best_sc = sc; best_P = P; }
            } else {
                P = best_P;
                cur_score = exact_eval_poly(P, fish_x, perim);
            }
        }
    }
    // V6 Final Pass: Global ROI Width-1 Spike & Width-2 Sardine-Exclusion Micro-Notch Packer (gain >= 1)
    {
        long long vp0 = 0;
        int sc0 = exact_eval_poly(P, fish_x, vp0);
        if (sc0 > best_sc) { best_sc = sc0; best_P = P; }
        P = best_P;
        exact_eval_poly(P, fish_x, perim);

        auto box_clear = [&](int xlo, int xhi, int ylo, int yhi, int skip_e) -> bool {
            int M = (int)P.size();
            for (int j = 0; j < M; ++j) {
                if (j == skip_e) continue;
                Pt c = P[j], d = P[(j + 1) % M];
                if (max(c.x, d.x) >= xlo && min(c.x, d.x) <= xhi &&
                    max(c.y, d.y) >= ylo && min(c.y, d.y) <= yhi) return false;
            }
            return true;
        };

        struct MN { double roi; int gain; long long dp; bool is_h; Pt a, b; int s1, s2, cn; };
        for (int round = 0; round < 3 && (int)P.size() + 4 <= 1000 && perim < 399950 && elapsed() < deadline_sec + 0.04; ++round) {
            int M = (int)P.size();
            vector<MN> pool;
            int max_d = 900;
            for (int i = 0; i < M; ++i) {
                Pt a = P[i], b = P[(i + 1) % M];
                if (a.y == b.y) {
                    int y0 = a.y, xlo = min(a.x, b.x), xhi = max(a.x, b.x);
                    if (xhi - xlo < 4) continue;
                    bool is_bot = (a.x < b.x);
                    auto it1 = lower_bound(fish_x.begin(), fish_x.end(), xlo + 1, [](const Fish &f, int v){ return f.x < v; });
                    auto it2 = upper_bound(fish_x.begin(), fish_x.end(), xhi - 1, [](int v, const Fish &f){ return v < f.x; });
                    for (auto it = it1; it != it2; ++it) {
                        int dyf = it->y - y0;
                        if (abs(dyf) > max_d || dyf == 0) continue;
                        bool outside = is_bot ? (dyf < 0) : (dyf > 0);
                        if (outside && it->val > 0) {
                            int yn = it->y; long long dp = 2LL * llabs(yn - y0);
                            if (perim + dp > 400000) continue;
                            int mlo = it->x, mhi = it->x + 1;
                            if (mlo <= xlo || mhi >= xhi) continue;
                            if (!box_clear(mlo, mhi, min(y0, yn), max(y0, yn), i)) continue;
                            int g = 0;
                            auto q1 = lower_bound(fish_x.begin(), fish_x.end(), mlo, [](const Fish &f, int v){ return f.x < v; });
                            for (auto q = q1; q != fish_x.end() && q->x <= mhi; ++q)
                                if (q->y >= min(y0, yn) && q->y <= max(y0, yn) && q->y != y0) g += q->val;
                            if (g > 0) pool.push_back({(double)g / (dp + 60.0), g, dp, true, a, b, is_bot ? mlo : mhi, is_bot ? mhi : mlo, yn});
                        } else if (!outside && it->val < 0) {
                            int mlo = it->x - 1, mhi = it->x + 1;
                            int yn = is_bot ? (it->y + 1) : (it->y - 1);
                            if (mlo <= xlo || mhi >= xhi || yn < 0 || yn > 100000 || yn == y0) continue;
                            long long dp = 2LL * llabs(yn - y0);
                            if (perim + dp > 400000) continue;
                            if (!box_clear(mlo, mhi, min(y0, yn), max(y0, yn), i)) continue;
                            int g = 0;
                            auto q1 = lower_bound(fish_x.begin(), fish_x.end(), it->x, [](const Fish &f, int v){ return f.x < v; });
                            for (auto q = q1; q != fish_x.end() && q->x == it->x; ++q)
                                if (is_bot ? (q->y >= y0 && q->y < yn) : (q->y > yn && q->y <= y0)) g -= q->val;
                            if (g > 0) pool.push_back({(double)g / (dp + 60.0), g, dp, true, a, b, is_bot ? mlo : mhi, is_bot ? mhi : mlo, yn});
                        }
                    }
                } else {
                    int x0 = a.x, ylo = min(a.y, b.y), yhi = max(a.y, b.y);
                    if (yhi - ylo < 4) continue;
                    bool is_right = (a.y < b.y);
                    auto it1 = lower_bound(fish_y.begin(), fish_y.end(), ylo + 1, [](const Fish &f, int v){ return f.y < v; });
                    auto it2 = upper_bound(fish_y.begin(), fish_y.end(), yhi - 1, [](int v, const Fish &f){ return v < f.y; });
                    for (auto it = it1; it != it2; ++it) {
                        int dxf = it->x - x0;
                        if (abs(dxf) > max_d || dxf == 0) continue;
                        bool outside = is_right ? (dxf > 0) : (dxf < 0);
                        if (outside && it->val > 0) {
                            int xn = it->x; long long dp = 2LL * llabs(xn - x0);
                            if (perim + dp > 400000) continue;
                            int mlo = it->y, mhi = it->y + 1;
                            if (mlo <= ylo || mhi >= yhi) continue;
                            if (!box_clear(min(x0, xn), max(x0, xn), mlo, mhi, i)) continue;
                            int g = 0;
                            auto q1 = lower_bound(fish_y.begin(), fish_y.end(), mlo, [](const Fish &f, int v){ return f.y < v; });
                            for (auto q = q1; q != fish_y.end() && q->y <= mhi; ++q)
                                if (q->x >= min(x0, xn) && q->x <= max(x0, xn) && q->x != x0) g += q->val;
                            if (g > 0) pool.push_back({(double)g / (dp + 60.0), g, dp, false, a, b, is_right ? mlo : mhi, is_right ? mhi : mlo, xn});
                        } else if (!outside && it->val < 0) {
                            int mlo = it->y - 1, mhi = it->y + 1;
                            int xn = is_right ? (it->x - 1) : (it->x + 1);
                            if (mlo <= ylo || mhi >= yhi || xn < 0 || xn > 100000 || xn == x0) continue;
                            long long dp = 2LL * llabs(xn - x0);
                            if (perim + dp > 400000) continue;
                            if (!box_clear(min(x0, xn), max(x0, xn), mlo, mhi, i)) continue;
                            int g = 0;
                            auto q1 = lower_bound(fish_y.begin(), fish_y.end(), it->y, [](const Fish &f, int v){ return f.y < v; });
                            for (auto q = q1; q != fish_y.end() && q->y == it->y; ++q)
                                if (is_right ? (q->x > xn && q->x <= x0) : (q->x >= x0 && q->x < xn)) g -= q->val;
                            if (g > 0) pool.push_back({(double)g / (dp + 60.0), g, dp, false, a, b, is_right ? mlo : mhi, is_right ? mhi : mlo, xn});
                        }
                    }
                }
            }
            if (pool.empty()) break;
            sort(pool.begin(), pool.end(), [](const MN &u, const MN &v){ return u.roi > v.roi; });
            int applied = 0;
            for (const auto &nc : pool) {
                if (applied >= 45 || (int)P.size() + 4 > 1000 || perim + nc.dp > 400000) break;
                int curM = (int)P.size(), ei = -1;
                for (int k = 0; k < curM; ++k)
                    if (P[k].x == nc.a.x && P[k].y == nc.a.y && P[(k + 1) % curM].x == nc.b.x && P[(k + 1) % curM].y == nc.b.y) { ei = k; break; }
                if (ei == -1) continue;
                int mlo = min(nc.s1, nc.s2), mhi = max(nc.s1, nc.s2);
                if (nc.is_h) {
                    if (!box_clear(mlo, mhi, min(nc.a.y, nc.cn), max(nc.a.y, nc.cn), ei)) continue;
                    vector<Pt> cand; cand.reserve(curM + 4);
                    for (int k = 0; k < curM; ++k) {
                        cand.push_back(P[k]);
                        if (k == ei) { cand.push_back({nc.s1, nc.a.y}); cand.push_back({nc.s1, nc.cn}); cand.push_back({nc.s2, nc.cn}); cand.push_back({nc.s2, nc.a.y}); }
                    }
                    P = move(cand);
                } else {
                    if (!box_clear(min(nc.a.x, nc.cn), max(nc.a.x, nc.cn), mlo, mhi, ei)) continue;
                    vector<Pt> cand; cand.reserve(curM + 4);
                    for (int k = 0; k < curM; ++k) {
                        cand.push_back(P[k]);
                        if (k == ei) { cand.push_back({nc.a.x, nc.s1}); cand.push_back({nc.cn, nc.s1}); cand.push_back({nc.cn, nc.s2}); cand.push_back({nc.a.x, nc.s2}); }
                    }
                    P = move(cand);
                }
                perim += nc.dp;
                ++applied;
            }
            if (applied == 0) break;
        }
    }
    long long vp = 0;
    int sc = exact_eval_poly(P, fish_x, vp);
    return (sc > best_sc) ? P : best_P;
}

static vector<int> make_bbox_uniform_axis(int lo, int hi, int cells, int shift) {
    lo = max(0, lo - 20); hi = min(100000, hi + 20);
    vector<int> v{lo};
    double step = (double)(hi - lo) / cells;
    for (int i = 1; i < cells; ++i) {
        int pos = lo + (int)llround(i * step) + shift;
        if (pos > v.back() + 20 && pos < hi - 20) v.push_back(pos);
    }
    v.push_back(hi);
    return v;
}

static vector<int> make_quantile_axis(const vector<int> &coords, int cells) {
    int lo = max(0, coords.front() - 20), hi = min(100000, coords.back() + 20);
    vector<int> v{lo};
    int n = (int)coords.size();
    for (int i = 1; i < cells; ++i) {
        int qpos = coords[(long long)i * n / cells];
        int upos = lo + (int)((long long)(hi - lo) * i / cells);
        int pos = (qpos * 2 + upos) / 3;
        if (pos > v.back() + 180 && pos < hi - 180) v.push_back(pos);
    }
    v.push_back(hi);
    return v;
}

int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    auto t_global = chrono::steady_clock::now();
    auto elapsed = [&]() { return chrono::duration<double>(chrono::steady_clock::now() - t_global).count(); };
    init_lut();

    int N = 0;
    if (!(cin >> N)) return 0;
    vector<Fish> fish(2 * N);
    vector<int> all_x, all_y; all_x.reserve(2 * N); all_y.reserve(2 * N);
    for (int i = 0; i < 2 * N; ++i) {
        cin >> fish[i].x >> fish[i].y;
        fish[i].val = (i < N) ? 1 : -1;
        all_x.push_back(fish[i].x); all_y.push_back(fish[i].y);
    }
    sort(all_x.begin(), all_x.end());
    sort(all_y.begin(), all_y.end());
    vector<Fish> fish_x = fish, fish_y = fish;
    sort(fish_x.begin(), fish_x.end(), [](const Fish &a, const Fish &b){ return a.x != b.x ? a.x < b.x : a.y < b.y; });
    sort(fish_y.begin(), fish_y.end(), [](const Fish &a, const Fish &b){ return a.y != b.y ? a.y < b.y : a.x < b.x; });

    uint64_t rng = 0x9e3779b97f4a7c15ULL ^ ((uint64_t)fish[0].x << 16) ^ fish[1].y;

    // Phase 1: Multi-Grid Exact Dinic Min-Cut Pareto Sweep + Width-1 Thin Bridges & Hole Slits (~0.55s)
    vector<pair<vector<int>, vector<int>>> grids;
    grids.push_back({make_bbox_uniform_axis(all_x.front(), all_x.back(), 72, 0),   make_bbox_uniform_axis(all_y.front(), all_y.back(), 72, 0)});
    grids.push_back({make_quantile_axis(all_x, 86),                                make_quantile_axis(all_y, 86)});
    grids.push_back({make_bbox_uniform_axis(all_x.front(), all_x.back(), 92, 420), make_bbox_uniform_axis(all_y.front(), all_y.back(), 92, 420)});

    vector<double> lambdas = {0.0022, 0.0034, 0.0048, 0.0066, 0.0090, 0.0125};
    GridState best_g;
    vector<Pt> best_poly = {{0, 0}, {10, 0}, {10, 10}, {0, 10}};
    int best_sc = -1;
    double best_lam = 0.0048;

    for (size_t gi = 0; gi < grids.size() && elapsed() < 0.60; ++gi) {
        GridState base;
        base.build(grids[gi].first, grids[gi].second, fish);
        for (double lam : lambdas) {
            if (elapsed() >= 0.60) break;
            GridState cand = solve_mincut_and_connect(base, lam, fish_x, fish_y);
            if (cand.sel_cnt == 0 || cand.perim > 400000 || cand.verts > 1000) continue;
            vector<Pt> poly = cand.extract_polygon();
            long long p = 0;
            int sc = exact_eval_poly(poly, fish_x, p);
            if (sc > best_sc) {
                best_sc = sc; best_poly = move(poly); best_g = move(cand); best_lam = lam;
            }
        }
    }

    // Phase 2: 2x Non-Thin Subdivision (~160x160) -> Narrow-Band Exact Dinic Min-Cut -> Protected LUT SA
    if (best_g.sel_cnt > 0 && elapsed() < 1.10) {
        GridState fine_g = best_g.subdivide_non_thin(fish);
        GridState best_fine = fine_g;
        int best_fine_sc = best_sc;
        for (double mult : {0.82, 1.00, 1.25}) {
            if (elapsed() >= 0.82) break;
            GridState nb = fine_g.narrow_band_mincut(best_lam * mult, 4, fish_x, fish_y);
            if (nb.sel_cnt > 0 && nb.perim <= 398500 && nb.verts <= 940) {
                vector<Pt> pnb = nb.extract_polygon();
                long long p = 0;
                int sc_nb = exact_eval_poly(pnb, fish_x, p);
                if (sc_nb > best_fine_sc) {
                    best_fine_sc = sc_nb;
                    best_fine = move(nb);
                    best_sc = sc_nb;
                    best_poly = move(pnb);
                }
            }
        }
        double sa_t = max(0.18, min(0.34, 1.12 - elapsed()));
        best_fine.run_sa(sa_t, 8.5, 0.03, rng, 880, 396500, max(0.0028, best_lam * 0.85));
        vector<Pt> poly_sa = best_fine.extract_polygon();
        long long p = 0;
        int sc_sa = exact_eval_poly(poly_sa, fish_x, p);
        if (sc_sa > best_sc) { best_sc = sc_sa; best_poly = move(poly_sa); }
    }

    // Phase 3: Zero-Perimeter Monotone Corner Staircase Splitting + 1px Sliding + Phase-3 SA up to 1.85s
    vector<Pt> poly_ref = refine_polygon_exact(best_poly, fish_x, fish_y, 1.85, t_global, rng);
    long long rp = 0;
    int sc_ref = exact_eval_poly(poly_ref, fish_x, rp);
    const vector<Pt> &ans = (sc_ref >= best_sc && sc_ref >= 0) ? poly_ref : best_poly;

    cout << ans.size() << "\n";
    for (const auto &p : ans) cout << p.x << " " << p.y << "\n";
    return 0;
}
