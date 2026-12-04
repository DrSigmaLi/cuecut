// Speech rate: words (English) or characters (Chinese) per second, per cue and over any time window.
//
// Counting, lang "zh": each Han character 1, each digit 1, each run of Latin letters 1; punctuation and spaces 0.
// lang "en": a word with its contraction or possessive is 1 (don't, Milgram's), a number is 1 (1963, 10,000, 62.3),
//   a hyphenated compound is one per part (well-known = 2).
// Time: a cue lasts from its voiced start to its voiced end when the cue carries `vstart`/`vend`, else its start and
// end. Pauses inside a cue count as speaking time; pauses between cues do not. Two rates per window:
//   net   = units / time inside cues      (how fast the voice talks)
//   gross = units / window length          (how much text the window carries, pauses included)
// A cue marked `approx` (times estimated, not aligned), shorter than 0.25 s, or empty is drawn grey and left out of
// every statistic.

const COUNT_ZH = /\p{Script=Han}|[0-9]|[A-Za-z]+/gu;
const COUNT_EN = /[A-Za-z]+(?:['’][A-Za-z]+)*|[0-9]+(?:[,.][0-9]+)*/g;

export function units(text, lang = 'en') {
  let n = 0;
  for (const _ of String(text ?? '').matchAll(lang === 'zh' ? COUNT_ZH : COUNT_EN)) n += 1;
  return n;
}

// The language of a cue list when none is configured: Chinese if any cue holds a Han character.
export function guessLang(cues) {
  return (cues || []).some((c) => /\p{Script=Han}/u.test(c.text ?? '')) ? 'zh' : 'en';
}

export function cueRates(cues, lang) {
  lang ??= guessLang(cues);
  return (cues || []).map((c) => {
    const a = c.vstart ?? c.start ?? 0, b = c.vend ?? c.end ?? 0;
    const u = units(c.text, lang), d = Math.max(0, b - a);
    const skip = !!c.approx || d < 0.25 || u === 0;
    return {id: c.id, start: a, end: b, text: c.text, units: u, dur: d, rate: d > 0 ? u / d : 0, skip};
  });
}

// Units and speaking time inside [a, b]. A cue cut by the window contributes the share of its units that matches the
// share of its time inside.
export function windowRate(rows, a, b) {
  let u = 0, speech = 0, n = 0;
  for (const r of rows) {
    if (r.skip || r.end <= a || r.start >= b) continue;
    const ov = Math.min(b, r.end) - Math.max(a, r.start);
    if (ov <= 0) continue;
    u += r.units * ov / r.dur;
    speech += ov;
    n += 1;
  }
  const span = Math.max(0, b - a);
  return {units: u, speech, span, cues: n, net: speech > 0.2 ? u / speech : null, gross: span > 0.2 ? u / span : null};
}

function quantile(sorted, q) {
  if (!sorted.length) return null;
  const i = (sorted.length - 1) * q, lo = Math.floor(i), hi = Math.ceil(i);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (i - lo);
}

export function rateStats(rows) {
  const ok = rows.filter((r) => !r.skip);
  const rates = ok.map((r) => r.rate).sort((x, y) => x - y);
  const u = ok.reduce((s, r) => s + r.units, 0), sp = ok.reduce((s, r) => s + r.dur, 0);
  return {
    cues: ok.length, skipped: rows.length - ok.length, units: u, speech: sp,
    net: sp > 0 ? u / sp : null, median: quantile(rates, 0.5), p10: quantile(rates, 0.1), p90: quantile(rates, 0.9),
  };
}

// Colour by the ratio to this cut's median cue rate ("faster or slower than this voice usually talks"):
// >= +15 % fast, >= +7 % quick, <= -15 % slow, else normal.
export const RATE_COLORS = {fast: '#e06c6c', quick: '#edc56d', ok: '#5fae74', slow: '#6fa8dc', skip: '#555b62'};
export function rateClass(rate, median) {
  if (rate == null || !median) return 'skip';
  const r = rate / median;
  return r >= 1.15 ? 'fast' : r >= 1.07 ? 'quick' : r <= 0.85 ? 'slow' : 'ok';
}

export const fmtRate = (r) => (r == null ? '—' : r.toFixed(1));
