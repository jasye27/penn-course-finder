import re
import time
from datetime import date
from urllib.parse import urljoin
from urllib.parse import urlencode

import pandas as pd
import requests
import streamlit as st

st.set_page_config(page_title="Penn Course Finder", layout="wide")
BASE = "https://penncoursereview.com/api/base/{term}/search/courses/"
SEASONS = {"A": "Spring", "B": "Summer", "C": "Fall"}
CURRENT_YEAR = date.today().year


def label(term):
    return f"{SEASONS[term[-1]]} {term[:4]}"


def codes(text):
    return list(dict.fromkeys(re.findall(r"[A-Z0-9]+", text.upper())))


def dept(course_id):
    return str(course_id).split("-")[0].upper()


def section_count(record):
    try:
        return int(record.get("num_sections") or 0)
    except (ValueError, TypeError):
        return 0


@st.cache_data(ttl=3600, show_spinner=False)
def api_query(term, expression):
    session = requests.Session()
    url = BASE.format(term=term) + ("?" + urlencode({"attributes": expression}) if expression else "")
    last_error = None
    for attempt in range(3):
        try:
            results = []
            next_url = url
            while next_url:
                response = session.get(next_url, timeout=25, headers={"Accept": "application/json", "User-Agent": "PennCourseFinder/2.1"})
                response.raise_for_status()
                payload = response.json()
                if isinstance(payload, list):
                    results.extend(payload)
                    next_url = None
                elif isinstance(payload, dict) and isinstance(payload.get("results"), list):
                    results.extend(payload["results"])
                    next_url = urljoin(next_url, payload["next"]) if payload.get("next") else None
                else:
                    raise ValueError("Unexpected API response format")
            return results
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(attempt + 1)
    raise RuntimeError(str(last_error))


@st.cache_data(ttl=3600, show_spinner=False)
def fetch(term, required, excluded):
    # Query required attributes together using documented AND (*) expression.
    records = api_query(term, "*".join(required))
    if excluded and records:
        excluded_ids = set()
        for attr in excluded:
            excluded_ids.update(str(r.get("id", "")) for r in api_query(term, attr))
        records = [r for r in records if str(r.get("id", "")) not in excluded_ids]
    return [{**r, "semester": term} for r in records]


def make_groups(rows):
    # Title-based grouping is a heuristic: cross-listings may have different titles.
    groups = {}
    for row in rows:
        title = str(row.get("title") or row.get("id") or "Untitled").strip()
        key = re.sub(r"[^a-z0-9]", "", title.lower())
        g = groups.setdefault(key, {"title": title, "codes": set(), "terms": set(), "offered": set(), "description": "", "rows": []})
        g["codes"].add(str(row.get("id", "")))
        g["terms"].add(row["semester"])
        if section_count(row) > 0:
            g["offered"].add(row["semester"])
        g["rows"].append(row)
        if len(str(row.get("description") or "")) > len(g["description"]):
            g["description"] = str(row.get("description") or "")
    return list(groups.values())


def recurrence(group, successful_terms, latest):
    """Rate historical recurrence for the next equivalent season, never the currently running term."""
    offered_terms = sorted(group["offered"])
    if not offered_terms or latest is None:
        return "Insufficient history", 0, 0, None, [], None

    # Most common offering season; tie-break toward the most recently offered season.
    seasons = [t[-1] for t in offered_terms]
    season = max(set(seasons), key=lambda s: (seasons.count(s), max(t for t in offered_terms if t.endswith(s))))
    latest_year = int(latest[:4])
    # Predict the next occurrence of that season strictly after the newest term.
    target_year = latest_year if f"{latest_year}{season}" > latest else latest_year + 1
    target = f"{target_year}{season}"
    past = [f"{target_year - i}{season}" for i in range(1, 5)]
    observed = [t for t in past if t in successful_terms]
    offered = [t for t in observed if t in group["offered"]]
    k, n = len(offered), len(observed)
    newest = max(offered) if offered else None
    if n < 3:
        rating = "Insufficient history"
    elif k == 0:
        rating = "No recent history"
    elif k >= 3 and past[0] in offered:
        rating = "High"
    elif k >= 2 or (k == 1 and past.index(offered[0]) <= 1):
        rating = "Moderate"
    else:
        rating = "Low"
    return rating, k, n, newest, observed, target


def query_value(name, default=""):
    val = st.query_params.get(name, default)
    return val if isinstance(val, str) else default


st.markdown("""<style>
[data-testid="stMarkdownContainer"] p, [data-testid="stMarkdownContainer"] li,
[data-testid="stHeading"] h1, [data-testid="stHeading"] h2, [data-testid="stHeading"] h3,
[data-testid="stWidgetLabel"] p, input, textarea,
[data-testid="stMetricValue"], [data-testid="stMetricLabel"] p {
font-family: "Times New Roman", Times, serif !important;
}
</style>""", unsafe_allow_html=True)
st.title("Penn Course Finder")
st.caption("Find courses that double-match requirements, and inspect how consistently they have run in the past.")

with st.sidebar:
    st.header("Basic search")
    a = st.text_input("Required attribute 1", value=query_value("a", "AUCD")).strip().upper()
    b = st.text_input("Required attribute 2 (optional)", value=query_value("b", "AUHT")).strip().upper()
    def year_param(key, default):
        try:
            return max(2019, min(CURRENT_YEAR + 1, int(query_value(key, str(default)))))
        except ValueError:
            return default
    year_start, year_end = st.slider("Search years", 2019, CURRENT_YEAR + 1,
        tuple(sorted((year_param("from", CURRENT_YEAR-3), year_param("to", CURRENT_YEAR+1)))))
    season_default = query_value("seasons", "AC")
    cols = st.columns(3)
    springs = cols[0].checkbox("Spring", "A" in season_default)
    summers = cols[1].checkbox("Summer", "B" in season_default)
    falls = cols[2].checkbox("Fall", "C" in season_default)
    seasons = [x for x,on in zip("ABC", (springs,summers,falls)) if on]
    ex1 = st.text_input("Excluded attribute 1 (optional)", value=query_value("ex", "AUFS")).strip().upper()
    with st.expander("Advanced filters"):
        extra_req = st.text_input("Additional required attributes (comma-separated)", value=query_value("more", ""), placeholder="e.g. ABBE")
        extra_ex = st.text_input("Additional excluded attributes (comma-separated)", value=query_value("not", ""), placeholder="e.g. AUNS")
        dept_in = st.text_input("Include departments (comma-separated)", value=query_value("din", ""), placeholder="e.g. NRSC, PSYC")
        dept_ex = st.text_input("Exclude departments (comma-separated)", value=query_value("dex", ""), placeholder="e.g. MATH")
        st.caption("Departments are AND-ed with required attributes. Multiple included departments mean NRSC OR PSYC, for example.")
        crosslist_exclude = st.checkbox("Exclude entire cross-listed course if any listing is in an excluded department", value=query_value("cross", "1") == "1")
    run = st.button("Find courses", type="primary", use_container_width=True)
    st.caption("The newest available semester is prioritized automatically. Historical results remain visible.")

required = list(dict.fromkeys([x for x in [a, b] if x] + codes(extra_req)))
excluded = list(dict.fromkeys([x for x in [ex1] if x] + codes(extra_ex)))
include_depts, exclude_depts = set(codes(dept_in)), set(codes(dept_ex))

if run:
    if not seasons:
        st.error("Select at least one semester season.")
    elif not required:
        st.error("Enter at least one required attribute.")
    elif any(not re.fullmatch(r"[A-Z0-9]{2,12}", x) for x in required + excluded):
        st.error("Attribute codes must contain 2–12 letters or digits.")
    elif set(required) & set(excluded):
        st.error("An attribute cannot be both required and excluded.")
    elif include_depts & exclude_depts:
        st.error("The same department cannot be both included and excluded.")
    else:
        today = date.today()
        upcoming = f"{today.year+1}A" if today.month >= 9 else f"{today.year}C" if today.month >= 5 else f"{today.year}B"
        terms = [f"{year}{season}" for year in range(year_end, year_start - 1, -1) for season in reversed(seasons) if f"{year}{season}" <= upcoming]
        all_rows, failures = [], {}
        if not terms:
            st.warning("No selected semesters fall within the currently plausible publication window.")
        progress = st.progress(0, text="Fetching term data…")
        for i, term in enumerate(terms):
            progress.progress(i / len(terms), text=f"Checking {label(term)} ({i+1}/{len(terms)})")
            try:
                all_rows.extend(fetch(term, tuple(required), tuple(excluded)))
            except Exception as exc:
                failures[term] = str(exc)
        progress.progress(1.0, text="Search complete")
        groups = make_groups(all_rows)
        kept = []
        for g in groups:
            depts = {dept(c) for c in g["codes"]}
            if crosslist_exclude and depts & exclude_depts:
                continue
            # Apply department rules to actual records, not just displayed codes.
            eligible = [r for r in g["rows"] if
                (not include_depts or dept(r["id"]) in include_depts)
                and dept(r["id"]) not in exclude_depts]
            kept.extend(make_groups(eligible))
        # Discover newest published term independently of attribute matches.
        # Only inspect plausible terms through the upcoming semester.
        today = date.today()
        upcoming = f"{today.year+1}A" if today.month >= 9 else f"{today.year}C" if today.month >= 5 else f"{today.year}B"
        candidates = terms
        latest = None
        for t in candidates:
            try:
                if any(section_count(r)>0 for r in api_query(t, "")):
                    latest = t
                    break
            except Exception:
                continue
        st.session_state["results_v2"] = {
            "groups": kept, "failures": failures, "terms": terms, "latest": latest,
            "required": required, "excluded": excluded,
            "departments": (sorted(include_depts), sorted(exclude_depts))
        }
        st.query_params.from_dict({"a": a, "b": b, "ex": ex1, "more": extra_req,
            "not": extra_ex, "din": dept_in, "dex": dept_ex,
            "from": str(year_start), "to": str(year_end), "seasons": "".join(seasons),
            "cross": "1" if crosslist_exclude else "0"})

def average(g, field):
    # Avoid weighting the same course code repeatedly across terms.
    by_code = {}
    for r in sorted(g["rows"], key=lambda r:r["semester"]):
        if isinstance(r.get(field), (int,float)):
            by_code[r["id"]] = r[field]
    return round(sum(by_code.values())/len(by_code),2) if by_code else None

if "results_v2" in st.session_state:
    data = st.session_state["results_v2"]
    successful = set(data["terms"]) - set(data["failures"])
    latest = data["latest"]
    groups = data["groups"]
    current = [g for g in groups if latest in g["offered"]]
    c1,c2,c3 = st.columns(3)
    c1.metric("Newest term matches", len(current) if latest and latest in successful else "Unknown")
    c2.metric("Matching courses", len(groups))
    c3.metric("Terms checked", f"{len(successful)}/{len(data['terms'])}")
    st.caption("Newest published term in search: " + (label(latest) if latest else "Could not establish") +
        " | Required: " + " AND ".join(data["required"]) + " | Excluded: " + (", ".join(data["excluded"]) or "None") +
        " | Departments included: " + (", ".join(data["departments"][0]) or "All") +
        " | Departments excluded: " + (", ".join(data["departments"][1]) or "None"))
    if data["failures"]:
        st.warning("Some semesters could not be retrieved. These are not counted as absences.")
        with st.expander("Retrieval errors"):
            for t,error in data["failures"].items():
                st.write(label(t)+": "+error)
    if not latest:
        st.warning("Newest published semester could not be established independently. Historical results are still shown.")
    if not groups:
        st.info("No matching courses in the successfully checked terms." if successful else "Search unavailable: no terms were retrieved successfully.")
    else:
        col1,col2,col3=st.columns([2,1,1])
        q=col1.text_input("Filter title or code",placeholder="e.g. HIST, American")
        view=col2.selectbox("Show",["All matches","Newest term only","Historical only"])
        offered_only=col3.checkbox("Hide catalog-only courses",False)
        visible=[g for g in groups if q.lower() in (g["title"]+" "+" ".join(g["codes"])).lower()
            and (not offered_only or g["offered"])
            and (view=="All matches" or (view=="Newest term only" and latest in g["offered"]) or (view=="Historical only" and latest not in g["offered"]))]
        visible.sort(key=lambda g:(latest not in g["offered"],g["title"].lower()))
        rows=[]
        for g in visible:
            rating,k,n,newest,observed,target=recurrence(g,successful,latest)
            rows.append({"Course":g["title"],"Codes":", ".join(sorted(g["codes"])),
                "Newest term": "Offered" if latest in g["offered"] else "Historical" if latest in successful else "Unknown",
                "Terms offered":", ".join(label(t) for t in sorted(g["offered"],reverse=True)),
                "Course quality":average(g,"course_quality"),"Instructor quality":average(g,"instructor_quality"),
                "Difficulty":average(g,"difficulty"),"Workload":average(g,"work_required"),
                "Recurrence":rating,"Next season":label(target) if target else "Unknown",
                "Recent frequency":f"{k}/{n}" if n else "—"})
        st.subheader(f"Results ({len(rows)})")
        if rows:
            df=pd.DataFrame(rows)
            st.dataframe(df,hide_index=True,use_container_width=True,height=min(720,40+35*len(rows)),
                column_config={x:st.column_config.NumberColumn(x,format="%.2f") for x in ["Course quality","Instructor quality","Difficulty","Workload"]})
            st.download_button("Download CSV",df.to_csv(index=False).encode("utf-8-sig"),"penn_course_matches.csv","text/csv")
            with st.expander("Course details and recurrence evidence"):
                index=st.selectbox("Choose a course",range(len(visible)),format_func=lambda i: rows[i]["Codes"]+" — "+rows[i]["Course"])
                g=visible[index]
                rating,k,n,newest,observed,target=recurrence(g,successful,latest)
                st.write(f"**{rating}** — next equivalent season: {label(target) if target else 'Unknown'}")
                st.write(f"Offered in {k} of {n} checked equivalent seasons (fixed four-season window).")
                st.write("Most recent offering: "+(label(max(g["offered"])) if g["offered"] else "None found"))
                if target:
                    past=[f"{int(target[:4])-i}{target[-1]}" for i in range(1,5)]
                    st.table(pd.DataFrame([{"Term":label(t),"Record":"Offered" if t in g["offered"] else "Not offered" if t in successful else "Not checked / unavailable"} for t in past]))
                st.caption("High: at least three offerings including the latest equivalent season. Moderate: at least two, or one in the two most recent seasons. Low: one older offering. Fewer than three checked seasons: insufficient history. Not a probability.")
                st.write(g["description"])
                st.caption("All catalog matches: "+", ".join(label(t) for t in sorted(g["terms"],reverse=True)))
        else:
            st.info("No rows match the display filters.")
    st.caption("Save a search by bookmarking the browser URL after pressing Find courses. Ratings are historical averages across returned course codes; cross-list grouping by title is approximate.")
else:
    st.write("Choose your attributes and semesters, then select Find courses.")
st.caption("Unofficial planning tool · Penn Labs course data. Historical recurrence does not guarantee future offerings.")
