// Fast side of Orion's independent, line-oriented regression oracles.
#include <algorithm>
#include <bit>
#include <cstdint>
#include <functional>
#include <iostream>
#include <limits>
#include <queue>
#include <sstream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

using I = std::int64_t;
using Mask = std::uint32_t;

struct Reader {
    std::istringstream in;
    int take(int lo, int hi) {
        I x;
        if (!(in >> x) || x < lo || x > hi) throw std::invalid_argument("integer");
        return static_cast<int>(x);
    }
    int number() { return take(-1000000000, 1000000000); }
};

static std::string lis(Reader& r) {
    const int n = r.take(0, 256);
    std::vector<int> tails;
    for (int i = 0; i < n; ++i) {
        const int x = r.number();
        const auto it = std::lower_bound(tails.begin(), tails.end(), x);
        if (it == tails.end()) tails.push_back(x);
        else *it = x;
    }
    return std::to_string(tails.size());
}

static std::string pack(Reader& r) {
    const int n = r.take(0, 18), cap = r.take(0, 512);
    std::vector<I> dp(cap + 1);
    for (int i = 0; i < n; ++i) {
        const int w = r.take(0, 512), v = r.number();
        for (int c = cap; c >= w; --c) dp[c] = std::max(dp[c], dp[c-w] + v);
    }
    return std::to_string(dp.back());
}

static std::string shortest(Reader& r) {
    const int n = r.take(1, 64), m = r.take(0, 256), s = r.take(0, n - 1);
    std::vector<std::vector<std::pair<int,int>>> adj(n);
    for (int i = 0; i < m; ++i) {
        const int a = r.take(0, n - 1), b = r.take(0, n - 1), w = r.take(0, 1000000000);
        adj[a].emplace_back(b, w);
    }
    using Item = std::pair<I, int>;
    std::priority_queue<Item, std::vector<Item>, std::greater<>> queue;
    constexpr I inf = std::numeric_limits<I>::max();
    std::vector<I> d(n, inf);
    d[s] = 0;
    queue.emplace(0,s);
    while (!queue.empty()) {
        const auto [dist, v] = queue.top();
        queue.pop();
        if (dist != d[v]) continue;
        for (const auto& [u, w] : adj[v]) {
            if (dist + w < d[u]) {
                d[u] = dist + w;
                queue.emplace(d[u], u);
            }
        }
    }
    std::ostringstream out;
    for (int i = 0; i < n; ++i) out << (i ? " " : "") << (d[i] == inf ? -1 : d[i]);
    return out.str();
}

static std::string matching(Reader& r) {
    const int n = r.take(1, 32), m = r.take(1, 32), k = r.take(0, 256);
    std::vector<std::vector<int>> adj(n);
    for (int i = 0; i < k; ++i) {
        const int x = r.take(0, n - 1), y = r.take(0, m - 1);
        adj[x].push_back(y);
    }
    std::vector<int> assigned(m, -1), seen(n, -1);
    auto augment = [&](auto&& visit, int v, int epoch) -> bool {
        if (seen[v] == epoch) return false;
        seen[v] = epoch;
        for (const int u : adj[v]) {
            if (assigned[u] == -1 || visit(visit, assigned[u], epoch)) {
                assigned[u] = v;
                return true;
            }
        }
        return false;
    };
    int size = 0;
    for (int i = 0; i < n; ++i) size += augment(augment, i, i);
    return std::to_string(size);
}

// Difference-array prefix integration via two Fenwick trees.
struct Tree {
    std::vector<I> data;
    explicit Tree(int n) : data(n + 1) {}
    void add(int pos, I delta) {
        for (int i = pos + 1; i < static_cast<int>(data.size()); i += i & -i) data[i] += delta;
    }
    I sum(int end) const {
        I total = 0;
        for (int i = end; i; i -= i & -i) total += data[i];
        return total;
    }
};

static std::string ranges(Reader& r) {
    const int n = r.take(1, 256), q = r.take(1, 256);
    Tree slope(n), offset(n);
    auto add = [&](int i, I x) { slope.add(i,x); offset.add(i,x * i); };
    auto prefix = [&](int i) { return slope.sum(i) * i - offset.sum(i); };
    std::ostringstream out;
    bool printed = false;
    for (int i = 0; i < q; ++i) {
        const int op = r.take(0,1), a = r.take(0,n-1), b = r.take(a+1,n);
        if (op == 0) {
            const I v = r.number();
            add(a,v);
            add(b,-v);
        } else {
            out << (printed ? " " : "") << prefix(b) - prefix(a);
            printed = true;
        }
    }
    if (!printed) throw std::invalid_argument("no query");
    return out.str();
}

struct Clause { Mask yes = 0, no = 0; };

// Exact maximum-weight assignment. Propagate unit clauses before branching.
// Never prune equal scores unless the mask tie-break is already decided.
struct Planner {
    Mask full, best = 0;
    I value = std::numeric_limits<I>::min();
    std::vector<int> weights;
    std::vector<Clause> clauses;

    void search(Mask on, Mask off) {
        Mask pending;
        do {
            pending = 0;
            for (const Clause& c : clauses) {
                if ((c.yes & on) || (c.no & off)) continue;
                const Mask choices = (c.yes | c.no) & ~(on | off);
                if (!choices) return;
                if (std::has_single_bit(choices)) {
                    on |= c.yes & choices;
                    off |= c.no & choices;
                    pending = choices;
                }
            }
        } while (pending);
        I bound = 0;
        Mask optimal = on;
        for (Mask bits = full & ~off; bits; bits &= bits - 1) {
            const int i = std::countr_zero(bits);
            const Mask bit = 1u << i;
            if ((on & bit) || weights[i] > 0) {
                bound += weights[i];
                optimal |= bit;
            }
        }
        if (bound < value || (bound == value && optimal >= best)) return;
        Mask split = 0;
        for (const Clause& c : clauses) {
            if ((c.yes & optimal) || (c.no & ~optimal)) continue;
            const Mask free = (c.yes | c.no) & ~(on | off);
            if (!free) return;
            if (!split || std::popcount(free) < std::popcount(split)) split = free;
        }
        if (!split) {
            best = optimal;
            value = bound;
            return;
        }
        const Mask pivot = split & (0u - split);
        search(on | pivot, off);
        search(on, off | pivot);
    }
};

static std::string plan(Reader& r) {
    const int n = r.take(1,20), m = r.take(0,128);
    Planner p{};
    p.full = (1u << n) - 1;
    for (int i = 0; i < n; ++i) p.weights.push_back(r.number());
    for (int j = 0; j < m; ++j) {
        const int k = r.take(1,40);
        Clause c;
        for (int i = 0; i < k; ++i) {
            const int lit = r.take(-n,n);
            if (!lit) throw std::invalid_argument("literal");
            (lit > 0 ? c.yes : c.no) |= 1u << (std::abs(lit)-1);
        }
        if (!(c.yes & c.no)) p.clauses.push_back(c);
    }
    p.search(0,0);
    if (p.value == std::numeric_limits<I>::min()) return "UNSAT";
    return std::to_string(p.value) + " " + std::to_string(p.best);
}

static std::string dispatch(const std::string& kind, Reader& r) {
    if (kind == "lis_length") return lis(r);
    if (kind == "knapsack01") return pack(r);
    if (kind == "shortest_paths") return shortest(r);
    if (kind == "matching") return matching(r);
    if (kind == "range_add_sum") return ranges(r);
    if (kind == "binary_plan") return plan(r);
    throw std::invalid_argument("unknown task");
}

int main() {
    std::string line;
    while (std::getline(std::cin,line)) {
        try {
            if (line.size() > 65536) throw std::invalid_argument("size");
            Reader r{std::istringstream(line)};
            std::string kind, trailing;
            r.in >> kind;
            const auto result = dispatch(kind,r);
            if (r.in >> trailing) throw std::invalid_argument("trailing data");
            std::cout << result << '\n';
        } catch (const std::exception&) {
            std::cout << "ERR\n";
        }
    }
}
