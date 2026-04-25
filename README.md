# Streamlit RRC / NAS Procedure Analyzer

This Streamlit app analyzes 5G NR and LTE modem trace logs and produces four operator-facing outputs for a selected procedure:

- an important-parameter table
- an L3 signalling call-flow table with UE and NW columns
- a UE-side / NW-side issue list for service-impacting abnormalities
- a problem description text area that summarizes the findings

## Supported filters

- 5G NR UE Power ON Procedure
- 5G NR NSA registration procedure
- 5G NR UE capability Info
- 5G NR UE IMS Registration procedure
- 5G NR UE connected mode to idle mode procedure
- 5G NR UE idle mode to connected mode procedure
- 5G NR UE IRAT procedure
- 5G NR Band Handover procedure
- LTE UE Power ON Procedure
- LTE UE capability Info
- LTE UE IMS Registration procedure
- LTE UE connected mode to idle mode procedure
- LTE UE idle mode to connected mode procedure
- LTE UE IRAT procedure
- LTE Band Handover procedure

## Run locally

```powershell
cd "C:\Users\pscha\Desktop\Projects\Android Apps\streamlit_log_analyzer"
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
streamlit run app.py
```

## Notes

- The parser reads the trace as a stream so it does not need to load the entire file into memory.
- `.streamlit/config.toml` raises the upload limit to 1024 MB so 1 GB traces can be selected in the UI.
- The provided `SA Registeration Full log.txt` is best matched by the `5G NR UE Power ON Procedure` and `5G NR UE capability Info` filters.
- Unsupported or sparse procedures still render gracefully, but they may show "no matching signalling flow" if the relevant markers do not exist in the current log.
