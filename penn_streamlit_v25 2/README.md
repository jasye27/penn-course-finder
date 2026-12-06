# Penn Course Finder v2.5

Unzip, stop the old Streamlit app with Control+C, then run:
```bash
cd ~/Downloads/penn_streamlit_v25
python3 -m streamlit run app.py
```
If dependencies are missing: python3 -m pip install -r requirements.txt

Spring/Fall are selected by default. The compact table is sortable by column headers, with newest-term matches first. Expand course details to inspect recurrence and descriptions. Bookmark the URL after searching to save filters. The table is a native Streamlit grid and can use its own font. Recurrence is a heuristic, not a forecast; missing terms are not counted as absences. Cross-list grouping is approximate. Newest published term is checked against unfiltered course listings within the selected range and seasons. Live API/UI testing remains to be done.
