//! Deliberately independent reference algorithms for the Orion line protocol.
use std::collections::VecDeque;
use std::io::{self, BufRead};
use std::str::SplitWhitespace;

type Checked<T> = Result<T, ()>;

struct Reader<'a>(SplitWhitespace<'a>);

impl Reader<'_> {
    fn take(&mut self, lo: i64, hi: i64) -> Checked<i64> {
        let x: i64 = self.0.next().ok_or(())?.parse().map_err(|_| ())?;
        (lo..=hi).contains(&x).then_some(x).ok_or(())
    }
    fn index(&mut self, lo: usize, hi: usize) -> Checked<usize> {
        Ok(self.take(lo as i64, hi as i64)? as usize)
    }
    fn number(&mut self) -> Checked<i64> {
        self.take(-1_000_000_000, 1_000_000_000)
    }
}

fn lis(r: &mut Reader) -> Checked<String> {
    let n = r.index(0, 256)?;
    let mut a = Vec::new();
    let mut dp = vec![1; n];
    for i in 0..n {
        a.push(r.number()?);
        for j in 0..i {
            if a[j] < a[i] {
                dp[i] = dp[i].max(dp[j] + 1);
            }
        }
    }
    Ok(dp.into_iter().max().unwrap_or(0).to_string())
}

// Exhaustive include/exclude handles zero weight and negative value.
fn subset(items: &[(usize, i64)], capacity: usize) -> i64 {
    match items.split_first() {
        Some((&(w, v), rest)) => {
            let skip = subset(rest, capacity);
            if w > capacity { skip } else { skip.max(v + subset(rest, capacity - w)) }
        }
        None => 0,
    }
}

fn pack(r: &mut Reader) -> Checked<String> {
    let n = r.index(0, 18)?;
    let cap = r.index(0, 512)?;
    let mut items = Vec::with_capacity(n);
    for _ in 0..n {
        items.push((r.index(0, 512)?, r.number()?));
    }
    Ok(subset(&items, cap).to_string())
}

fn shortest(r: &mut Reader) -> Checked<String> {
    let n = r.index(1, 64)?;
    let m = r.index(0, 256)?;
    let source = r.index(0, n - 1)?;
    let mut edges = Vec::with_capacity(m);
    for _ in 0..m {
        edges.push((r.index(0, n - 1)?, r.index(0, n - 1)?, r.take(0, 1_000_000_000)?));
    }
    // Bellman-Ford with early convergence, including disconnected components.
    let mut dist = vec![i64::MAX; n];
    dist[source] = 0;
    for _ in 1..n {
        let mut changed = false;
        for &(a, b, w) in &edges {
            if dist[a] != i64::MAX && dist[b] > dist[a] + w {
                dist[b] = dist[a] + w;
                changed = true;
            }
        }
        if !changed { break; }
    }
    Ok(dist.iter().map(|&x| if x == i64::MAX { -1 } else { x })
           .map(|x| x.to_string()).collect::<Vec<_>>().join(" "))
}

fn matching(r: &mut Reader) -> Checked<String> {
    let n = r.index(1, 32)?;
    let m = r.index(1, 32)?;
    let k = r.index(0, 256)?;
    let source = n + m;
    let target = source + 1;
    let size = target + 1;
    // Unit capacity flow via residual breadth-first search.
    let mut adj = vec![vec![false; size]; size];
    for i in 0..n { adj[source][i] = true; }
    for row in &mut adj[n..source] { row[target] = true; }
    for _ in 0..k {
        adj[r.index(0, n - 1)?][n + r.index(0, m - 1)?] = true;
    }
    let mut total = 0;
    loop {
        let mut queue = VecDeque::from([source]);
        let mut from = vec![size; size];
        from[source] = source;
        while let Some(v) = queue.pop_front() {
            for (u, &open) in adj[v].iter().enumerate() {
                if open && from[u] == size {
                    from[u] = v;
                    queue.push_back(u);
                }
            }
        }
        if from[target] == size { break; }
        let mut v = target;
        while v != source {
            let parent = from[v];
            adj[parent][v] = false;
            adj[v][parent] = true;
            v = parent;
        }
        total += 1;
    }
    Ok(total.to_string())
}

fn ranges(r: &mut Reader) -> Checked<String> {
    let n = r.index(1, 256)?;
    let q = r.index(1, 256)?;
    let mut values = vec![0i64; n];
    let mut answers = Vec::new();
    for _ in 0..q {
        let op = r.index(0, 1)?;
        let a = r.index(0, n - 1)?;
        let b = r.index(a + 1, n)?;
        if op == 0 {
            let change = r.number()?;
            for v in &mut values[a..b] { *v += change; }
        } else {
            answers.push(values[a..b].iter().sum::<i64>().to_string());
        }
    }
    if answers.is_empty() { return Err(()); }
    Ok(answers.join(" "))
}

// Gray-order exhaustive enumeration. Update the objective for a single
// changed bit at each step. No propagation, pruning or solver dependency.
fn plan(r: &mut Reader) -> Checked<String> {
    let n = r.index(1, 20)?;
    let m = r.index(0, 128)?;
    let weights = (0..n).map(|_| r.number()).collect::<Checked<Vec<_>>>()?;
    let mut clauses = Vec::new();
    for _ in 0..m {
        let len = r.index(1, 40)?;
        let (mut positive, mut negative) = (0usize, 0usize);
        for _ in 0..len {
            let lit = r.take(-(n as i64), n as i64)?;
            if lit == 0 { return Err(()); }
            let bit = 1usize << (lit.unsigned_abs() - 1);
            if lit > 0 { positive |= bit; } else { negative |= bit; }
        }
        clauses.push((positive, negative));
    }
    let mut best = i64::MIN;
    let mut selected = 0;
    let mut score = 0;
    for i in 0..(1usize << n) {
        let mask = i ^ (i >> 1);
        if i != 0 {
            let j = i.trailing_zeros() as usize;
            if mask & (1 << j) == 0 { score -= weights[j]; } else { score += weights[j]; }
        }
        if score < best || (score == best && mask >= selected) { continue; }
        if clauses.iter().all(|&(p, q)| (mask & p) != 0 || (!mask & q) != 0) {
            best = score;
            selected = mask;
        }
    }
    Ok(if best == i64::MIN { "UNSAT".to_string() } else { format!("{best} {selected}") })
}

fn solve(line: &str) -> Checked<String> {
    if line.len() > 65536 { return Err(()); }
    let mut r = Reader(line.split_whitespace());
    let result = match r.0.next() {
        Some("lis_length") => lis(&mut r),
        Some("knapsack01") => pack(&mut r),
        Some("shortest_paths") => shortest(&mut r),
        Some("matching") => matching(&mut r),
        Some("range_add_sum") => ranges(&mut r),
        Some("binary_plan") => plan(&mut r),
        _ => Err(()),
    }?;
    if r.0.next().is_some() { return Err(()); }
    Ok(result)
}

fn main() -> io::Result<()> {
    for line in io::stdin().lock().lines() {
        println!("{}", solve(&line?).as_deref().unwrap_or("ERR"));
    }
    Ok(())
}
