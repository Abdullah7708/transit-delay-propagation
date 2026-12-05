/*
 * Explorer core: decode the published rows, filter them, aggregate them
 * and write them back out as CSV. No DOM: explore.html uses these in the
 * browser, and they run unchanged under Node for testing.
 *
 * Definitions match describe.py: early < -60 s, late > +300 s; the 95% CI
 * of a mean is mean +/- 1.96 * sd / sqrt(n), with the n - 1 sd.
 */
(function (root) {
  "use strict";

  var TYPES = { u1: Uint8Array, u2: Uint16Array, i2: Int16Array, i4: Int32Array };
  var HIST_LO = -600, HIST_HI = 1800, HIST_STEP = 60;
  var HIST_BINS = (HIST_HI - HIST_LO) / HIST_STEP + 2;   // + under and over

  function todIndex(s) {
    var h = Math.floor(s / 3600) % 24;
    return h < 6 ? 0 : h < 9 ? 1 : h < 15 ? 2 : h < 19 ? 3 : 4;
  }

  function decode(meta, buffer) {
    var D = { meta: meta, n: meta.rows };
    meta.columns.forEach(function (c) {
      D[c.name] = new TYPES[c.type](buffer, c.offset, meta.rows);
    });
    var n = D.n, i;
    D.tod = new Uint8Array(n);
    D.hour = new Uint8Array(n);
    var lo = 0, hi = 0, maxSeq = 0, maxHour = 0;
    for (i = 0; i < n; i++) {
      var s = D.sched[i];
      D.tod[i] = todIndex(s);
      D.hour[i] = Math.floor(s / 3600);
      if (D.dev[i] < lo) lo = D.dev[i];
      if (D.dev[i] > hi) hi = D.dev[i];
      if (D.seq[i] > maxSeq) maxSeq = D.seq[i];
      if (D.hour[i] > maxHour) maxHour = D.hour[i];
    }
    D.devMin = lo; D.devMax = hi; D.maxSeq = maxSeq; D.maxHour = maxHour;
    D.nDates = meta.dates.length;
    D.nRoutes = meta.routes.length;
    D.nTrips = meta.trips.length;
    D.nStops = meta.stops.length;
    D.weekend = Uint8Array.from(meta.dates, function (d) { return d.day_type === "weekend" ? 1 : 0; });
    D.tripDir = Uint8Array.from(meta.trips, function (t) { return t.direction_id; });
    // dates in calendar order, whatever order the dictionary holds them in
    var order = meta.dates.map(function (d, k) { return k; })
      .sort(function (a, b) { return meta.dates[a].date < meta.dates[b].date ? -1 : 1; });
    D.dateRank = new Uint8Array(D.nDates);
    D.dateByRank = order;
    order.forEach(function (k, r) { D.dateRank[k] = r; });
    D.runStamp = new Uint32Array(D.nDates * D.nTrips);
    D.stampNow = 0;
    return D;
  }

  /*
   * f = { routes: [route index...] | null, dirs: ["route:dir"...] | null,
   *       day: "all" | "weekday" | "weekend", tods: bitmask of 5 blocks,
   *       from: date rank, to: date rank, stop: stop index or -1 }
   * Returns the matching row indices, in dataset order.
   */
  function select(D, f) {
    var okDate = new Uint8Array(D.nDates), k;
    for (k = 0; k < D.nDates; k++) {
      var r = D.dateRank[k];
      var dayOk = f.day === "all" || (f.day === "weekend") === (D.weekend[k] === 1);
      okDate[k] = r >= f.from && r <= f.to && dayOk ? 1 : 0;
    }
    var okRD = new Uint8Array(D.nRoutes * 2);
    for (k = 0; k < D.nRoutes; k++) {
      for (var d = 0; d < 2; d++) {
        var routeOk = !f.routes || f.routes.indexOf(k) >= 0;
        var dirOk = !f.dirs || f.dirs.indexOf(k + ":" + d) >= 0;
        okRD[k * 2 + d] = routeOk && dirOk ? 1 : 0;
      }
    }
    var tods = f.tods, stop = f.stop, n = D.n;
    var out = new Uint32Array(n), m = 0;
    var date = D.date, route = D.route, trip = D.trip, tod = D.tod, st = D.stop, dir = D.tripDir;
    for (var i = 0; i < n; i++) {
      if (!okDate[date[i]]) continue;
      if (!okRD[route[i] * 2 + dir[trip[i]]]) continue;
      if (!((tods >> tod[i]) & 1)) continue;
      if (stop >= 0 && st[i] !== stop) continue;
      out[m++] = i;
    }
    return out.slice(0, m);
  }

  function medianFromCounts(counts, offset, n) {
    if (!n) return NaN;
    var k1 = Math.floor((n - 1) / 2), k2 = Math.floor(n / 2), v1 = NaN, v2 = NaN, seen = 0;
    for (var v = 0; v < counts.length; v++) {
      if (!counts[v]) continue;
      var next = seen + counts[v];
      if (isNaN(v1) && k1 < next) v1 = v + offset;
      if (k2 < next) { v2 = v + offset; break; }
      seen = next;
    }
    return (v1 + v2) / 2;
  }

  function meanCI(n, sum, sumsq) {
    if (!n) return null;
    var mean = sum / n;
    if (n < 2) return { n: n, mean: mean, sd: NaN, lo: NaN, hi: NaN };
    var v = (sumsq - n * mean * mean) / (n - 1);
    var sd = Math.sqrt(v > 0 ? v : 0), half = 1.96 * sd / Math.sqrt(n);
    return { n: n, mean: mean, sd: sd, lo: mean - half, hi: mean + half };
  }

  function summarize(D, idx) {
    var R = D.nRoutes, S = D.maxSeq + 1, H = D.maxHour + 1, T = D.nDates;
    var off = -D.devMin, span = D.devMax - D.devMin + 1;
    var cnt = new Float64Array(R), sum = new Float64Array(R);
    var early = new Float64Array(R), late = new Float64Array(R), runs = new Float64Array(R);
    var med = []; for (var r = 0; r < R; r++) med.push(new Uint32Array(span));
    var pN = new Float64Array(R * S), pS = new Float64Array(R * S), pQ = new Float64Array(R * S);
    var hN = new Float64Array(R * H), hS = new Float64Array(R * H), hQ = new Float64Array(R * H);
    var dN = new Float64Array(R * T), dS = new Float64Array(R * T);
    var sN = new Float64Array(D.nStops), sS = new Float64Array(D.nStops), sA = new Float64Array(D.nStops);
    var sR = new Uint8Array(D.nStops);
    var hist = new Float64Array(R * HIST_BINS);

    D.stampNow = (D.stampNow + 1) >>> 0;
    if (D.stampNow === 0) { D.runStamp.fill(0); D.stampNow = 1; }
    var stamp = D.stampNow, runStamp = D.runStamp, nTrips = D.nTrips;
    var EARLY = D.meta.early_s, LATE = D.meta.late_s;

    for (var j = 0; j < idx.length; j++) {
      var i = idx[j], rt = D.route[i], v = D.dev[i], sq = v * v;
      cnt[rt]++; sum[rt] += v;
      if (v < EARLY) early[rt]++; else if (v > LATE) late[rt]++;
      med[rt][v + off]++;
      var p = rt * S + D.seq[i]; pN[p]++; pS[p] += v; pQ[p] += sq;
      var h = rt * H + D.hour[i]; hN[h]++; hS[h] += v; hQ[h] += sq;
      var dr = rt * T + D.dateRank[D.date[i]]; dN[dr]++; dS[dr] += v;
      var s = D.stop[i]; sN[s]++; sS[s] += v; sA[s] += v < 0 ? -v : v; sR[s] |= 1 << rt;
      var b = v < HIST_LO ? 0 : v >= HIST_HI ? HIST_BINS - 1 : 1 + Math.floor((v - HIST_LO) / HIST_STEP);
      hist[rt * HIST_BINS + b]++;
      var run = D.date[i] * nTrips + D.trip[i];
      if (runStamp[run] !== stamp) { runStamp[run] = stamp; runs[rt]++; }
    }

    var out = { n: idx.length, routes: [], byPos: [], byHour: [], byDate: [], hist: [], byStop: [] };
    var all = new Uint32Array(span), tot = { n: 0, sum: 0, early: 0, late: 0, runs: 0 };
    for (r = 0; r < R; r++) {
      var n = cnt[r];
      for (var k = 0; k < span; k++) all[k] += med[r][k];
      tot.n += n; tot.sum += sum[r]; tot.early += early[r]; tot.late += late[r]; tot.runs += runs[r];
      out.routes.push({
        route: r, n: n, runs: runs[r], mean: n ? sum[r] / n : NaN,
        median: medianFromCounts(med[r], D.devMin, n),
        early: n ? early[r] / n : NaN, late: n ? late[r] / n : NaN,
        ontime: n ? (n - early[r] - late[r]) / n : NaN
      });
      var pos = [], hrs = [], dts = [], hs = [];
      for (k = 0; k < S; k++) { var m = meanCI(pN[r * S + k], pS[r * S + k], pQ[r * S + k]); if (m) { m.x = k; pos.push(m); } }
      for (k = 0; k < H; k++) { m = meanCI(hN[r * H + k], hS[r * H + k], hQ[r * H + k]); if (m) { m.x = k; hrs.push(m); } }
      for (k = 0; k < T; k++) { var c = dN[r * T + k]; if (c) dts.push({ x: k, n: c, mean: dS[r * T + k] / c }); }
      for (k = 0; k < HIST_BINS; k++) hs.push({ x: k, n: hist[r * HIST_BINS + k], share: n ? hist[r * HIST_BINS + k] / n : 0 });
      out.byPos.push({ route: r, n: n, points: pos });
      out.byHour.push({ route: r, n: n, points: hrs });
      out.byDate.push({ route: r, n: n, points: dts });
      out.hist.push({ route: r, n: n, points: hs });
    }
    for (k = 0; k < D.nStops; k++) {
      if (sN[k]) out.byStop.push({ stop: k, n: sN[k], mean: sS[k] / sN[k], meanAbs: sA[k] / sN[k], routes: sR[k] });
    }
    out.runs = tot.runs;
    out.mean = tot.n ? tot.sum / tot.n : NaN;
    out.median = medianFromCounts(all, D.devMin, tot.n);
    out.early = tot.n ? tot.early / tot.n : NaN;
    out.late = tot.n ? tot.late / tot.n : NaN;
    out.ontime = tot.n ? (tot.n - tot.early - tot.late) / tot.n : NaN;
    return out;
  }

  // Stable counting sort of row indices by deviation.
  function sortByDev(D, idx, descending) {
    var off = -D.devMin, span = D.devMax - D.devMin + 1;
    var counts = new Uint32Array(span + 1), j;
    for (j = 0; j < idx.length; j++) {
      var key = D.dev[idx[j]] + off;
      counts[(descending ? span - 1 - key : key) + 1]++;
    }
    for (j = 1; j <= span; j++) counts[j] += counts[j - 1];
    var out = new Uint32Array(idx.length);
    for (j = 0; j < idx.length; j++) {
      var k = D.dev[idx[j]] + off;
      out[counts[descending ? span - 1 - k : k]++] = idx[j];
    }
    return out;
  }

  function csvLine(D, i) {
    var M = D.meta, s = D.sched[i], v = D.dev[i], hw = D.headway[i], dk = D.date[i];
    return M.dates[dk].date + "," + M.routes[D.route[i]] + "," + M.trips[D.trip[i]].id + "," +
      D.seq[i] + "," + M.stops[D.stop[i]].id + "," + s + "," + (s + v) + "," + v + ",," +
      D.nstops[i] + "," + (hw === M.headway_null ? "" : hw) + "," + M.dates[dk].day_type + "," +
      M.tod_blocks[D.tod[i]] + "\r\n";
  }

  // The CSV for these rows, in the published file's exact format, as
  // chunks for a Blob (a single 39 MB string is needlessly heavy).
  function toCSV(D, idx) {
    var parts = [D.meta.header + "\r\n"], buf = [];
    for (var j = 0; j < idx.length; j++) {
      buf.push(csvLine(D, idx[j]));
      if (buf.length === 20000) { parts.push(buf.join("")); buf = []; }
    }
    if (buf.length) parts.push(buf.join(""));
    return parts;
  }

  var api = {
    decode: decode, select: select, summarize: summarize, sortByDev: sortByDev,
    toCSV: toCSV, todIndex: todIndex,
    HIST: { lo: HIST_LO, hi: HIST_HI, step: HIST_STEP, bins: HIST_BINS }
  };
  root.ExploreCore = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof self !== "undefined" ? self : globalThis);
