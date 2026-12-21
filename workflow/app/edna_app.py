#!/usr/bin/env python3
"""DEMO front end for the eDNA workflow database. One user, no logins, for demonstration only.

  python3 app/edna_app.py [--port 8050]

Needs only standard Python and the psql program. The database connection comes from the usual PostgreSQL
settings (PGHOST, PGPORT, PGDATABASE, PGUSER), e.g. after:  source db/start_test_db.sh FOLDER
It listens on this machine only (127.0.0.1). To open it from a laptop, tunnel the port over ssh:
  ssh -L 8050:localhost:8050 USER@THIS_MACHINE      then browse to http://localhost:8050
"""
import argparse, html, json, re, secrets, socket, subprocess, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

TOKEN = secrets.token_hex(16)          # every form carries it, so only pages served by this app can change data
E = lambda v: html.escape("" if v is None else str(v))
TYPES = ["sample", "field negative control", "positive control"]


class DbError(Exception): pass


def psql(sql, **params):
    args = ["psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1"]
    for k, v in params.items(): args += ["-v", f"{k}={'' if v is None else v}"]
    r = subprocess.run(args, input=sql, capture_output=True, text=True)
    if r.returncode: raise DbError(r.stderr.strip() or "database error")
    return r.stdout


def rows(sql, **params):
    """Run a SELECT and return a list of dicts. Values are passed to psql as variables (:'name'), never pasted into the SQL."""
    out = psql(f"SELECT coalesce(json_agg(t), '[]'::json) FROM ({sql}) t;", **params)
    return json.loads(out) if out.strip() else []


def friendly(err, uid=""):
    m = str(err)
    if "sample_wilderlab_uid_key" in m:
        who = rows("SELECT voyage_id, samp_name FROM sample WHERE wilderlab_uid = :'u'", u=uid)
        return f"Barcode {uid} is already on sample {who[0]['samp_name']} ({who[0]['voyage_id']})." if who else f"Barcode {uid} is already in use."
    if "sample_wilderlab_uid_check" in m: return f"'{uid}' is not a Wilderlab kit number: it must be 5 or 6 digits."
    if "sample_voyage_id_samp_name_key" in m: return "A sample with that name already exists in this voyage."
    if "invalid input syntax" in m or "out of range" in m: return "One of the values is not in the expected format (check dates and numbers)."
    if "sample_decimal_latitude_check" in m or "sample_decimal_longitude_check" in m: return "Latitude must be between -90 and 90 and longitude between -180 and 180."
    if "sample_check" in m: return "The end time is before the start time."
    return "The database refused the change: " + m.splitlines()[0][:200]


CSS = """
*{box-sizing:border-box} body{margin:0;font:15px/1.45 system-ui,-apple-system,Segoe UI,Arial,sans-serif;color:#1c2b33;background:#f4f6f7}
header{background:#12414f;color:#fff;padding:12px 24px;display:flex;align-items:baseline;gap:18px;flex-wrap:wrap}
header a{color:#fff;text-decoration:none} header .t{font-size:18px;font-weight:600} header .demo{background:#e8a33d;color:#1c2b33;border-radius:4px;padding:1px 8px;font-size:12px;font-weight:600}
main{max-width:1180px;margin:0 auto;padding:20px 24px 60px} h1{font-size:22px;margin:6px 0 4px} h2{font-size:16px;margin:26px 0 8px}
.sub{color:#5b6b73;margin:0 0 14px} nav.tabs{display:flex;gap:4px;border-bottom:2px solid #cfd8dc;margin:14px 0 18px;flex-wrap:wrap}
nav.tabs a{padding:8px 14px;text-decoration:none;color:#33474f;border-radius:6px 6px 0 0} nav.tabs a.on{background:#12414f;color:#fff}
table{border-collapse:collapse;width:100%;background:#fff;border:1px solid #d5dde0} th,td{padding:7px 10px;text-align:left;border-bottom:1px solid #e6ecee;vertical-align:top}
th{background:#eaf0f2;font-weight:600;font-size:13px} td.n,th.n{text-align:right;font-variant-numeric:tabular-nums} tr.ctrl td{background:#fff8e8}
.card{background:#fff;border:1px solid #d5dde0;border-radius:8px;padding:16px 18px;margin:0 0 16px}
.msg{padding:10px 14px;border-radius:6px;margin:0 0 16px;background:#e3f3e6;border:1px solid #9fcfa8} .msg.err{background:#fde8e6;border-color:#e2a29b}
.steps{display:flex;gap:6px;flex-wrap:wrap;margin:6px 0} .step{padding:3px 10px;border-radius:12px;font-size:12.5px;background:#e3e9eb;color:#5b6b73}
.step.done{background:#1f7a55;color:#fff} .step.part{background:#e8a33d;color:#1c2b33}
label{display:block;font-weight:600;font-size:13px;margin:10px 0 3px} input,select,textarea{font:inherit;padding:7px 9px;border:1px solid #b6c2c7;border-radius:5px;width:100%;background:#fff}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:0 18px} .hint{color:#5b6b73;font-size:12.5px;font-weight:400}
button{font:inherit;font-weight:600;padding:8px 16px;border:0;border-radius:5px;background:#12414f;color:#fff;cursor:pointer;margin-top:14px} button.small{padding:3px 9px;font-size:12.5px;margin:0;background:#6b7c85}
.scan input{font-size:26px;padding:12px;letter-spacing:2px;max-width:340px} .big{font-size:20px;font-weight:600} .pill{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;background:#e3e9eb}
.pill.ctrl{background:#f6d99a} #map{border:1px solid #d5dde0;border-radius:8px;background:#e9f2f6;margin-bottom:16px;overflow:hidden;line-height:0} a.btn{display:inline-block;margin:4px 8px 4px 0;padding:6px 12px;border:1px solid #12414f;border-radius:5px;text-decoration:none;color:#12414f;background:#fff;font-size:13.5px}
.muted{color:#7d8b92} main a{color:#12618a} td:first-child,td.n{white-space:nowrap} .nw{white-space:nowrap}
"""

CHART_JS = r"""
function drawChart(el, pts) {
  // Plain position chart drawn in the page itself: no map tiles, nothing fetched from the internet.
  const W = Math.max(el.clientWidth || 1100, 400), H = 380, P = 46, NS = "http://www.w3.org/2000/svg";
  const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  let la0 = Math.min(...pts.map(p => p.lat)), la1 = Math.max(...pts.map(p => p.lat)), lo0 = Math.min(...pts.map(p => p.lon)), lo1 = Math.max(...pts.map(p => p.lon));
  const mid = (la0 + la1) / 2, k = Math.cos(mid * Math.PI / 180);
  const need = Math.max(la1 - la0, (lo1 - lo0) * k * (H - 2 * P) / (W - 2 * P), 0.4) * 1.25;          // degrees of latitude the frame must span
  const sc = (H - 2 * P) / need, cx = W / 2, cy = H / 2, clo = (lo0 + lo1) / 2;
  const X = lon => cx + (lon - clo) * k * sc, Y = lat => cy - (lat - mid) * sc;
  const latTop = mid + (cy - 8) / sc, latBot = mid - (H - cy - 8) / sc, lonL = clo - (cx - 8) / (k * sc), lonR = clo + (W - cx - 8) / (k * sc);
  const step = [0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10].find(s => (latTop - latBot) / s <= 6) || 10, dp = step < 0.1 ? 2 : (step < 1 ? (step === 0.25 ? 2 : 1) : 0);
  const lab = (v, pos, neg) => Math.abs(v).toFixed(dp) + "°" + (v < 0 ? neg : pos);
  let s = `<svg xmlns="${NS}" viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img" aria-label="Sample positions"><rect width="${W}" height="${H}" fill="#e9f2f6"/>`;
  for (let v = Math.ceil(latBot / step) * step; v <= latTop; v += step)
    s += `<line x1="0" x2="${W}" y1="${Y(v)}" y2="${Y(v)}" stroke="#c3d5dd"/><text x="6" y="${Y(v) - 4}" font-size="11.5" fill="#5b6b73">${lab(v, "N", "S")}</text>`;
  for (let v = Math.ceil(lonL / step) * step; v <= lonR; v += step)
    s += `<line y1="0" y2="${H}" x1="${X(v)}" x2="${X(v)}" stroke="#c3d5dd"/><text x="${X(v) + 4}" y="${H - 6}" font-size="11.5" fill="#5b6b73">${lab(v, "E", "W")}</text>`;
  if (pts.length > 1) s += `<polyline fill="none" stroke="#12414f" stroke-width="2" stroke-dasharray="4 6" points="${pts.map(p => X(p.lon) + "," + Y(p.lat)).join(" ")}"/>`;
  pts.forEach((p, i) => { const x = X(p.lon), y = Y(p.lat), left = x > W - 190;
    s += `<g><title>${esc(p.name)} | ${esc(p.t)} UTC | ${p.lat.toFixed(5)}, ${p.lon.toFixed(5)}</title><circle cx="${x}" cy="${y}" r="7" fill="#1f7a55" stroke="#fff" stroke-width="2"/>` +
         `<text x="${left ? x - 12 : x + 12}" y="${y + 4}" font-size="12.5" fill="#1c2b33" text-anchor="${left ? "end" : "start"}" paint-order="stroke" stroke="#e9f2f6" stroke-width="4">${esc(p.name)}</text></g>`; });
  const km = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000].filter(d => d / 111.2 * sc <= 180).pop() || 1, bar = km / 111.2 * sc;
  s += `<g transform="translate(${W - bar - 22},${H - 26})"><line x1="0" x2="${bar}" y1="0" y2="0" stroke="#1c2b33" stroke-width="2"/><line x1="0" x2="0" y1="-5" y2="5" stroke="#1c2b33" stroke-width="2"/>` +
       `<line x1="${bar}" x2="${bar}" y1="-5" y2="5" stroke="#1c2b33" stroke-width="2"/><text x="${bar / 2}" y="-8" font-size="11.5" text-anchor="middle" fill="#1c2b33">${km} km</text></g>`;
  s += `<text x="${W - 10}" y="16" font-size="11.5" text-anchor="end" fill="#5b6b73">Positions on a plain grid (no basemap). Hover a point for details.</text></svg>`;
  el.innerHTML = s;
}
"""


def page(title, body, voyage=None, tab=None, msg="", err=False):
    tabs = ""
    if voyage:
        v = quote(voyage)
        items = [("samples", "Samples and map", f"/voyage/{v}"), ("scan", "Scan barcodes", f"/voyage/{v}/scan"), ("add", "Add a sample or control", f"/voyage/{v}/add"),
                 ("results", "Results and publication", f"/voyage/{v}/results")]
        tabs = '<nav class="tabs">' + "".join(f'<a class="{"on" if k == tab else ""}" href="{u}">{E(n)}</a>' for k, n, u in items) + "</nav>"
    note = f'<div class="msg{" err" if err else ""}">{E(msg)}</div>' if msg else ""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{E(title)}</title><style>{CSS}</style></head><body><header><a class='t' href='/'>eDNA data publication workflow</a>"
            f"<span class='demo'>DEMO</span><span>one user, test database</span></header><main>"
            f"{'<h1>' + E(voyage) + '</h1>' if voyage else ''}{tabs}{note}{body}</main></body></html>")


def steps(s):
    def st(name, n, of):
        cls = "done" if of and n >= of else ("part" if n else "")
        return f'<span class="step {cls}">{E(name)}{f" {n}/{of}" if of else ""}</span>'
    n = s["samples"]
    return ('<div class="steps">' + st("sampled", s["with_position"] + s["controls"], n) + st("barcode scanned", s["with_lab_barcode"], n) + st("sent to lab", s["sent_to_lab"], n)
            + st("lab results", s["with_results"], n) + st("NCBI accessions", s["read_files_with_accession"], s["read_files"])
            + f'<span class="step {"done" if s["publications"] else ""}">published: {s["publications"]}</span></div>')


STATUS_SQL = """SELECT v.*, vo.project_name, (SELECT count(*) FROM sample s WHERE s.voyage_id = v.voyage_id AND s.sample_type <> 'sample') AS controls
                FROM v_voyage_status v JOIN voyage vo USING (voyage_id)"""


def home(qs):
    vs = rows(STATUS_SQL + " ORDER BY voyage_id")
    body = "<h1>Voyages</h1><p class='sub'>Where each voyage is up to, from planning to publication.</p>"
    if not vs: body += "<div class='card'>No voyages in the database yet. Load one with <code>bin/db_load.py</code> or <code>app/demo_data.sql</code>.</div>"
    for s in vs:
        body += (f"<div class='card'><a class='big' href='/voyage/{quote(s['voyage_id'])}'>{E(s['voyage_id'])}</a> <span class='muted'>{E(s['project_name'])}</span>"
                 f"<div class='muted'>{s['samples']} samples, {s['controls']} of them controls; {s['read_files']} read files</div>{steps(s)}</div>")
    return page("Voyages", body, msg=qs.get("msg", ""), err="err" in qs)


def samples(v, qs):
    ss = rows("""SELECT samp_name, sample_type, entry_source, filter_no, wilderlab_uid, to_char(sampling_start AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI') AS start_utc,
                        decimal_latitude AS lat, decimal_longitude AS lon, samp_size, samp_size_unit, qc_flags, date_sent, extra->>'notes' AS notes
                 FROM sample WHERE voyage_id = :'v' ORDER BY sampling_start NULLS LAST, samp_name""", v=v)
    st = rows(STATUS_SQL + " WHERE v.voyage_id = :'v'", v=v)
    if not st: return None
    pts = [{"name": s["samp_name"], "lat": s["lat"], "lon": s["lon"], "t": s["start_utc"]} for s in ss if s["lat"] is not None]
    body = steps(st[0]) + ("<div id='map'></div>" if pts else "<div class='card muted'>No sample has a position yet.</div>")
    body += "<table><tr><th>Sample</th><th>Type</th><th>Entered from</th><th class='n'>Filter</th><th>Lab barcode</th><th>Start (UTC)</th><th class='n'>Latitude</th><th class='n'>Longitude</th><th class='n'>Volume</th><th>Sent</th><th>Notes</th></tr>"
    for s in ss:
        c = s["sample_type"] != "sample"
        pos = (f"<td class='n'>{s['lat']:.5f}</td><td class='n'>{s['lon']:.5f}</td>" if s["lat"] is not None else
               f"<td colspan='2' class='muted'>{'control: no position' if c else 'set from the vessel track when the pipeline runs'}</td>")
        vol = f"{s['samp_size']:g} {E(s['samp_size_unit'] or '')}" if s["samp_size"] is not None else ""
        body += (f"<tr class='{'ctrl' if c else ''}'><td>{E(s['samp_name'])}</td><td><span class='pill {'ctrl' if c else ''}'>{E(s['sample_type'])}</span></td><td>{E(s['entry_source'])}</td>"
                 f"<td class='n'>{E(s['filter_no'])}</td><td>{E(s['wilderlab_uid']) or '<span class=muted>not scanned</span>'}</td><td class='nw'>{E(s['start_utc'])}</td>{pos}"
                 f"<td class='n'>{vol}</td><td class='nw'>{E(s['date_sent'])}</td><td>{E(' '.join(x for x in (s['notes'], s['qc_flags']) if x))}</td></tr>")
    q = quote(v)
    body += (f"</table><h2>Files for the pipeline</h2><p class='sub'>What was entered here, in the layouts the workflow reads.</p>"
             f"<a class='btn' href='/voyage/{q}/export/tracking.csv'>Sample tracking table</a><a class='btn' href='/voyage/{q}/export/uids.csv'>Sample names and lab barcodes</a>"
             f"<a class='btn' href='/voyage/{q}/export/manual_samples.csv'>Hand-entered samples and controls</a>")
    if pts:
        data = json.dumps(pts).replace("</", "<\\/")
        body += f"<script>{CHART_JS}\ndrawChart(document.getElementById('map'), {data});</script>"
    return page(v, body, v, "samples", qs.get("msg", ""), "err" in qs)


def scan(v, qs):
    ss = rows("SELECT samp_name, sample_type, filter_no, wilderlab_uid, date_sent FROM sample WHERE voyage_id = :'v' ORDER BY (wilderlab_uid IS NOT NULL), filter_no NULLS LAST, samp_name", v=v)
    if not ss and not rows("SELECT 1 AS x FROM voyage WHERE voyage_id = :'v'", v=v): return None
    todo = [s for s in ss if not s["wilderlab_uid"]]
    pick = qs.get("for") if qs.get("for") in [s["samp_name"] for s in ss] else (todo[0]["samp_name"] if todo else "")
    q = quote(v); tok = f"<input type='hidden' name='token' value='{TOKEN}'>"
    if pick:
        body = (f"<div class='card scan'><div class='muted'>{len(todo)} of {len(ss)} samples still need a barcode</div><p>Scan the kit barcode for <span class='big'>{E(pick)}</span></p>"
                f"<form method='post' action='/voyage/{q}/scan'>{tok}<input type='hidden' name='samp_name' value='{E(pick)}'>"
                f"<input name='uid' autofocus autocomplete='off' inputmode='numeric' placeholder='scan or type'> <button>Save</button>"
                f"<div class='hint'>A USB scanner types the number and presses Enter. The page then moves to the next sample.</div></form></div>")
    else:
        body = "<div class='card'><span class='big'>Every sample has a barcode.</span></div>"
    body += (f"<div class='card'><form method='post' action='/voyage/{q}/sent'>{tok}<label>Filters posted to the lab on <span class='hint'>(sets the date for every scanned sample that has none)</span></label>"
             f"<input type='date' name='date_sent' required style='max-width:200px'> <button>Record</button></form></div>")
    body += "<table><tr><th>Sample</th><th>Type</th><th class='n'>Filter</th><th>Lab barcode</th><th>Sent</th><th></th></tr>"
    for s in ss:
        act = (f"<form method='post' action='/voyage/{q}/clear' style='margin:0'>{tok}<input type='hidden' name='samp_name' value='{E(s['samp_name'])}'><button class='small'>Clear</button></form>"
               if s["wilderlab_uid"] else f"<a href='/voyage/{q}/scan?for={quote(s['samp_name'])}'>scan this one</a>")
        body += (f"<tr class='{'ctrl' if s['sample_type'] != 'sample' else ''}'><td>{E(s['samp_name'])}</td><td>{E(s['sample_type'])}</td><td class='n'>{E(s['filter_no'])}</td>"
                 f"<td>{E(s['wilderlab_uid']) or '<span class=muted>not scanned</span>'}</td><td>{E(s['date_sent'])}</td><td>{act}</td></tr>")
    return page(v, body + "</table>", v, "scan", qs.get("msg", ""), "err" in qs)


def add(v, qs):
    if not rows("SELECT 1 AS x FROM voyage WHERE voyage_id = :'v'", v=v): return None
    opts = "".join(f"<option>{E(t)}</option>" for t in TYPES)
    body = (f"<div class='card'><p class='sub'>For anything that did not go through the Quokka: a field control filtered by hand, a Niskin bottle sample. It can be entered at any time.</p>"
            f"<form method='post' action='/voyage/{quote(v)}/add'><input type='hidden' name='token' value='{TOKEN}'><div class='grid'>"
            "<div><label>Sample name</label><input name='samp_name' required maxlength='80'></div>"
            f"<div><label>Type</label><select name='sample_type'>{opts}</select></div>"
            "<div><label>Start time (UTC)</label><input type='datetime-local' name='start' required step='1'></div>"
            "<div><label>End time (UTC) <span class='hint'>optional</span></label><input type='datetime-local' name='end' step='1'></div>"
            "<div><label>Volume filtered (mL) <span class='hint'>optional</span></label><input name='samp_size' inputmode='decimal'></div>"
            "<div><label>Lab barcode <span class='hint'>optional, can be scanned later</span></label><input name='uid' inputmode='numeric' autocomplete='off'></div>"
            "<div><label>Latitude <span class='hint'>optional</span></label><input name='lat' inputmode='decimal'></div>"
            "<div><label>Longitude <span class='hint'>optional</span></label><input name='lon' inputmode='decimal'></div>"
            "<div><label>Collected with <span class='hint'>optional</span></label><input name='device' placeholder='syringe, Niskin bottle ...'></div></div>"
            "<label>Notes <span class='hint'>optional</span></label><textarea name='notes' rows='2'></textarea>"
            "<div class='hint' style='margin-top:8px'>A control gets no position. For a sample, leave latitude and longitude empty to take the position from the vessel track when the pipeline runs.</div>"
            "<button>Add</button></form></div>")
    return page(v, body, v, "add", qs.get("msg", ""), "err" in qs)


def results(v, qs):
    if not rows("SELECT 1 AS x FROM voyage WHERE voyage_id = :'v'", v=v): return None
    tx = rows("""SELECT coalesce(scientific_name, 'Unidentified') AS name, taxon_rank, taxon_group, aphia_id, worms_status, string_agg(DISTINCT assay, ', ' ORDER BY assay) AS assays,
                        coalesce(sum(reads) FILTER (WHERE sample_type = 'sample'), 0) AS reads, count(DISTINCT samp_name) FILTER (WHERE sample_type = 'sample') AS in_samples,
                        coalesce(sum(reads) FILTER (WHERE sample_type <> 'sample'), 0) AS control_reads
                 FROM v_detection WHERE voyage_id = :'v' GROUP BY 1, 2, 3, 4, 5 ORDER BY reads DESC, name LIMIT 300""", v=v)
    lib = rows("""SELECT s.samp_name, s.sample_type, l.assay, l.filename, l.input_read_count, l.sra_accession, l.biosample_accession, l.bioproject_accession
                  FROM library l JOIN sample s USING (sample_id) WHERE s.voyage_id = :'v' ORDER BY s.samp_name, l.assay""", v=v)
    pub = rows("SELECT target, identifier, published, notes FROM publication WHERE voyage_id = :'v' ORDER BY target, identifier", v=v)
    if not tx and not lib: return page(v, "<div class='card muted'>No lab results loaded for this voyage yet.</div>", v, "results")
    nsp = sum(1 for t in tx if t["reads"]); matched = sum(1 for t in tx if t["aphia_id"])
    body = (f"<div class='card'><span class='big'>{nsp}</span> taxa detected in samples, <span class='big'>{matched}</span> matched to WoRMS, "
            f"<span class='big'>{sum(t['reads'] for t in tx):,}</span> reads. Rows in amber also had reads in a control.</div>"
            "<table><tr><th>Taxon (lab identification)</th><th>Rank</th><th>Group</th><th>Assays</th><th class='n'>Reads in samples</th><th class='n'>Samples</th><th class='n'>Reads in controls</th><th>WoRMS AphiaID</th></tr>")
    for t in tx:
        w = (f"{E(t['aphia_id'])} <span class='muted'>{E(t['worms_status'])}</span>" if t["aphia_id"] else "<span class='muted'>no match</span>")
        body += (f"<tr class='{'ctrl' if t['control_reads'] else ''}'><td>{E(t['name'])}</td><td>{E(t['taxon_rank'])}</td><td>{E(t['taxon_group'])}</td><td>{E(t['assays'])}</td>"
                 f"<td class='n'>{t['reads']:,}</td><td class='n'>{t['in_samples']}</td><td class='n'>{t['control_reads'] or ''}</td><td>{w}</td></tr>")
    body += "</table><h2>Read files and NCBI accessions</h2><table><tr><th>Sample</th><th>Assay</th><th>File</th><th class='n'>Reads</th><th>SRA run</th><th>BioSample</th><th>BioProject</th></tr>"
    for l in lib:
        body += (f"<tr class='{'ctrl' if l['sample_type'] != 'sample' else ''}'><td>{E(l['samp_name'])}</td><td>{E(l['assay'])}</td><td>{E(l['filename'])}</td><td class='n'>{(l['input_read_count'] or 0):,}</td>"
                 f"<td>{E(l['sra_accession']) or '<span class=muted>pending</span>'}</td><td>{E(l['biosample_accession'])}</td><td>{E(l['bioproject_accession'])}</td></tr>")
    body += "</table><h2>Published</h2>" + ("<table><tr><th>Where</th><th>Identifier</th><th>Date</th><th>Notes</th></tr>" + "".join(
        f"<tr><td>{E(p['target'])}</td><td>{E(p['identifier'])}</td><td>{E(p['published'])}</td><td>{E(p['notes'])}</td></tr>" for p in pub) + "</table>" if pub
        else "<div class='card muted'>Nothing recorded as published yet.</div>")
    return page(v, body, v, "results")


EXPORTS = {
    "tracking.csv": "SELECT * FROM v_sample_tracking WHERE voyage_id = :'v' ORDER BY samp_name",
    "uids.csv": "SELECT samp_name, wilderlab_uid FROM sample WHERE voyage_id = :'v' AND wilderlab_uid IS NOT NULL ORDER BY samp_name",
    "manual_samples.csv": """SELECT samp_name, sample_type, to_char(sampling_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') AS sampling_start_utc,
           to_char(sampling_end AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') AS sampling_end_utc, samp_size, samp_size_unit, wilderlab_uid,
           CASE WHEN extra->>'position_entered_by_hand' = 'yes' THEN decimal_latitude END AS "decimalLatitude",
           CASE WHEN extra->>'position_entered_by_hand' = 'yes' THEN decimal_longitude END AS "decimalLongitude",
           extra->>'samp_collect_device' AS samp_collect_device, extra->>'notes' AS notes
           FROM sample WHERE voyage_id = :'v' AND entry_source = 'manual' ORDER BY sampling_start, samp_name""",
}


def export(v, name):
    return psql(f"COPY ({EXPORTS[name]}) TO STDOUT WITH (FORMAT csv, HEADER true);", v=v)


def do_post(path, f):
    m = re.fullmatch(r"/voyage/([^/]+)/(scan|clear|sent|add)", path)
    if not m: return None
    v, what = m.group(1), m.group(2); back = f"/voyage/{quote(v)}/{'add' if what == 'add' else 'scan'}"
    g = lambda k: (f.get(k, [""])[0] or "").strip()
    ok = lambda msg, to=back: f"{to}?msg={quote(msg)}"; bad = lambda msg, to=back: f"{to}?err=1&msg={quote(msg)}"
    try:
        if what == "scan":
            uid = g("uid")
            if not uid: return bad("Nothing was scanned.")
            n = psql("UPDATE sample SET wilderlab_uid = :'u' WHERE voyage_id = :'v' AND samp_name = :'s' RETURNING 1;", u=uid, v=v, s=g("samp_name"))
            return ok(f"Barcode {uid} saved for {g('samp_name')}.") if n.strip() else bad("That sample is not in this voyage.")
        if what == "clear":
            psql("UPDATE sample SET wilderlab_uid = NULL, date_sent = NULL WHERE voyage_id = :'v' AND samp_name = :'s';", v=v, s=g("samp_name"))
            return ok(f"Barcode cleared for {g('samp_name')}.")
        if what == "sent":
            n = psql("UPDATE sample SET date_sent = :'d'::date WHERE voyage_id = :'v' AND wilderlab_uid IS NOT NULL AND date_sent IS NULL RETURNING 1;", d=g("date_sent"), v=v)
            return ok(f"{len(n.split())} samples recorded as posted on {g('date_sent')}.")
        if what == "add":
            if g("sample_type") not in TYPES: return bad("Choose a sample type from the list.")
            if (g("lat") == "") != (g("lon") == ""): return bad("Give both latitude and longitude, or neither.")
            ctrl = g("sample_type") != "sample"
            extra = {k: x for k, x in (("notes", g("notes")), ("samp_collect_device", g("device")), ("position_entered_by_hand", "yes" if g("lat") and not ctrl else "")) if x}
            psql("""INSERT INTO sample (voyage_id, samp_name, sample_type, entry_source, wilderlab_uid, sampling_start, sampling_end, decimal_latitude, decimal_longitude,
                                        samp_size, samp_size_unit, extra)
                    VALUES (:'v', :'s', :'t', 'manual', NULLIF(:'u', ''), (:'a' || ' UTC')::timestamptz, (COALESCE(NULLIF(:'b', ''), :'a') || ' UTC')::timestamptz,
                            NULLIF(:'la', '')::float8, NULLIF(:'lo', '')::float8, NULLIF(:'z', '')::float8, 'mL', :'x'::jsonb);""",
                 v=v, s=g("samp_name"), t=g("sample_type"), u=g("uid"), a=g("start").replace("T", " "), b=g("end").replace("T", " "),
                 la="" if ctrl else g("lat"), lo="" if ctrl else g("lon"), z=g("samp_size"), x=json.dumps(extra))
            return ok(f"{g('samp_name')} added as {g('sample_type')}.", f"/voyage/{quote(v)}")
    except DbError as e:
        return bad(friendly(e, g("uid")))


class H(BaseHTTPRequestHandler):
    def send(self, code, body, ctype="text/html; charset=utf-8", extra=()):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        for k, v in extra: self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path); qs = {k: v[0] for k, v in parse_qs(u.query).items()}; p = u.path.rstrip("/") or "/"
        try:
            if p == "/": return self.send(200, home(qs))
            m = re.fullmatch(r"/voyage/([^/]+)(?:/(scan|add|results))?", p)
            if m:
                v = m.group(1); out = {None: samples, "scan": scan, "add": add, "results": results}[m.group(2)](v, qs)
                return self.send(200, out) if out else self.send(404, page("Not found", "<div class='card'>No such voyage.</div>"))
            m = re.fullmatch(r"/voyage/([^/]+)/export/([a-z_]+\.csv)", p)
            if m and m.group(2) in EXPORTS:
                return self.send(200, export(m.group(1), m.group(2)), "text/csv; charset=utf-8",
                                 [("Content-Disposition", f'attachment; filename="{re.sub(r"[^A-Za-z0-9_-]", "_", m.group(1))}_{m.group(2)}"')])
            self.send(404, page("Not found", "<div class='card'>Page not found.</div>"))
        except DbError as e:
            self.send(500, page("Database problem", f"<div class='msg err'>The database could not be reached or refused the query.<br><code>{E(str(e)[:400])}</code></div>"))

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 100000: return self.send(413, "too large", "text/plain")
        f = parse_qs(self.rfile.read(n).decode(errors="replace"), keep_blank_values=True)
        if f.get("token", [""])[0] != TOKEN: return self.send(403, page("Refused", "<div class='msg err'>This form is out of date. Reload the page and try again.</div>"))
        to = do_post(urlparse(self.path).path.rstrip("/"), f)
        if not to: return self.send(404, "not found", "text/plain")
        self.send(303, "", extra=[("Location", to)])

    def log_message(self, fmt, *a): sys.stderr.write("%s  %s\n" % (self.log_date_time_string(), fmt % a))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8050)
    a = ap.parse_args()
    try: psql("SELECT 1 FROM v_voyage_status LIMIT 1;")
    except (DbError, FileNotFoundError) as e:
        sys.exit(f"ERROR: cannot use the database. Is psql on PATH, the server running, and db/schema.sql loaded?\n  {e}")
    try: srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)
    except OSError as e: sys.exit(f"ERROR: port {a.port} cannot be used ({e}). Try another, e.g. --port {a.port + 1}")
    host = socket.gethostname()
    print(f"eDNA demo app running on {host}, port {a.port} (this machine only).\n"
          f"From your laptop, in a NEW terminal:   ssh -L {a.port}:localhost:{a.port} YOUR_USER@{host}\n"
          f"then open   http://localhost:{a.port}   in a browser. Stop the app with Ctrl+C.", flush=True)
    try: srv.serve_forever()
    except KeyboardInterrupt: print("\nstopped")
