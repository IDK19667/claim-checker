// Pure grade math. Used by the app and by tests. Never touches stored data.
export const SCALE = [[93,'A'],[90,'A-'],[87,'B+'],[83,'B'],[80,'B-'],[77,'C+'],[73,'C'],[70,'C-'],[67,'D+'],[63,'D'],[60,'D-'],[0,'F']];
export const letter = p => p == null ? '--' : SCALE.find(([m]) => p + 1e-9 >= m)[1];
const PTS = {A:4,'A-':3.7,'B+':3.3,B:3,'B-':2.7,'C+':2.3,C:2,'C-':1.7,'D+':1.3,D:1,'D-':0.7,F:0};

// asg: {cat, score, total, extra, dropped}; score null = not graded yet (ignored).
// cats: [{name, weight}]. If no category has weight>0, plain total points.
export function courseGrade(cats, asg) {
  const live = asg.filter(a => a.score != null && !a.dropped && !isNaN(a.score));
  const sum = list => {
    let e = 0, p = 0;
    for (const a of list) { e += +a.score; if (!a.extra) p += +a.total || 0; }
    return p > 0 ? e / p : null;   // all-extra-credit category has no base: ignored
  };
  const weighted = (cats || []).filter(c => c.weight > 0);
  if (!weighted.length) { const r = sum(live); return r == null ? null : r * 100; }
  let num = 0, den = 0;
  for (const c of weighted) {
    const r = sum(live.filter(a => a.cat === c.name));
    if (r == null) continue;          // empty category: its weight is redistributed
    num += c.weight * r; den += c.weight;
  }
  return den ? (num / den) * 100 : null;
}

// Score needed on a final worth weightPct% of the grade to end at target%.
export function neededOnFinal(current, weightPct, target, max = 100) {
  if (current == null || !(weightPct > 0 && weightPct <= 100)) return { ok: false, msg: 'Enter a final weight between 1 and 100.' };
  const w = weightPct / 100, need = (target - (1 - w) * current) / w;
  if (need <= 0) return { ok: true, need: 0, msg: 'Already secured, even with a 0 on the final.' };
  if (need > max + 1e-9) return { ok: false, need, msg: `Impossible: you would need ${need.toFixed(1)}% and the most you can score is ${max}%.` };
  return { ok: true, need, msg: `You need ${need.toFixed(2)}% on the final.` };
}

// courses: [{pct, level:'reg'|'honors'|'ap', credits}]. Ungraded courses skipped.
export function gpa(courses) {
  let q = 0, c = 0;
  for (const x of courses) {
    if (x.pct == null) continue;
    const L = letter(x.pct), cr = x.credits ?? 1;
    const bonus = L === 'F' ? 0 : x.level === 'ap' ? 1 : x.level === 'honors' ? 0.5 : 0;
    q += (PTS[L] + bonus) * cr; c += cr;
  }
  return c ? q / c : null;
}
