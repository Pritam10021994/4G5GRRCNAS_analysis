from __future__ import annotations

import re
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from typing import BinaryIO

import pandas as pd

from procedure_catalog import PROCEDURE_CONFIGS, ProcedureConfig


HEADER_PATTERN = re.compile(
    r"^(?P<seq>\d+),\s*(?P<thread>\d+),\s*(?P<tick>\d+),\s*"
    r"(?P<timestamp>\d{2}:\d{2}:\d{2}:\d{3}\s+\d{4}/\d{2}/\d{2}),\s*"
    r"(?P<module>[^,]+),.*?\[(?P<direction>MS->NW|NW->MS)\]\s*(?P<message>.+)$"
)
MESSAGE_TYPE_PATTERN = re.compile(r"Message type:\s*([A-Za-z0-9 \-/]+?)(?:\s*\(|$)")
MCC_PATTERN = re.compile(r"Mobile Country Code \(MCC\):\s*([^(]+?)\s*\((\d+)\)")
MNC_PATTERN = re.compile(r"Mobile Network Code \(MNC\):\s*([^(]+?)\s*\((\d+)\)")
CELL_PATTERNS = (
    re.compile(r"(SSB_ARFCN|NARFCN)\[(\d+)\],\s*PCI\[(\d+)\]"),
    re.compile(r"EARFCN\[(\d+)\],\s*PCI\[(\d+)\]"),
)
TIMESTAMP_FORMAT = "%H:%M:%S:%f %Y/%m/%d"

PARAMETER_HELP = {
    "Technology": "Decoded radio/core domain for the selected procedure.",
    "Matched Events": "How many signalling events were mapped to the selected filter.",
    "Start Time": "First event timestamp seen for the filtered procedure.",
    "End Time": "Last event timestamp seen for the filtered procedure.",
    "Duration (s)": "Elapsed time between first and last filtered events.",
    "Anchor / Cell": "Serving frequency and PCI seen around the selected procedure.",
    "PLMN": "Operator identity extracted from NAS/RRC contents.",
    "Registration Type": "Indicates whether the UE attempted initial, periodic, or mobility update registration.",
    "AMF Identifier": "Identifies the serving AMF during 5GS registration.",
    "GUAMI Type": "Shows how the AMF registration identity was signalled.",
    "5G-GUTI": "Temporary 5GS identity allocated by the network.",
    "Tracking Area": "TAC information returned by the network.",
    "Allowed NSSAI": "Allowed slice information signalled during registration.",
    "Requested NR Bands": "NR bands requested or reported in capability exchange.",
    "Requested LTE Bands": "LTE bands requested or reported in capability exchange.",
    "NAS Security": "Negotiated NAS ciphering and integrity algorithms.",
    "RRC Security": "Negotiated RRC ciphering and integrity algorithms.",
    "IMS VoPS": "IMS voice support indicator that affects IMS voice availability.",
    "T3512": "Periodic registration update timer returned by the network.",
    "T3502": "Back-off / retry related timer used by mobility management.",
    "Release Cause": "Release reason that may explain why the session dropped to idle.",
    "Redirect Info": "Whether the release carried redirection guidance.",
    "T320": "Cell reselection priority timer returned during LTE release.",
    "Detach Type": "Detach context that may have interrupted service continuity.",
}


@dataclass
class LogEvent:
    sequence: int
    timestamp: str
    module: str
    direction: str
    raw_message: str
    header_message: str
    display_message: str
    layer: str
    body_lines: list[str]
    body_text: str
    search_blob: str
    tokens: set[str]


@dataclass
class AnalysisResult:
    config: ProcedureConfig
    matched_events: list[LogEvent]
    parameters: pd.DataFrame
    call_flow: pd.DataFrame
    issues: pd.DataFrame
    description: str


def normalize_token(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", value.strip()).strip("_")
    return re.sub(r"_+", "_", cleaned).upper()


def _clean_header_message(raw_message: str) -> str:
    return raw_message.split("(", 1)[0].strip()


def _extract_message_types(body_text: str) -> list[str]:
    return [match.group(1).strip() for match in MESSAGE_TYPE_PATTERN.finditer(body_text)]


def _extract_protocol_prefix(body_text: str) -> str:
    if "5G mobility management messages" in body_text:
        return "5GMM"
    if "EPS mobility management messages" in body_text:
        return "EMM"
    if "EPS session management messages" in body_text:
        return "ESM"
    return ""


def _build_tokens(header_message: str, body_text: str) -> set[str]:
    tokens = {normalize_token(header_message)}
    protocol_prefix = _extract_protocol_prefix(body_text)
    for message_type in _extract_message_types(body_text):
        tokens.add(normalize_token(message_type))
        if protocol_prefix:
            tokens.add(f"{protocol_prefix}_{normalize_token(message_type)}")

    lowered = body_text.lower()
    if "ue-capabilityrequestfilternr" in lowered:
        tokens.add("NR_UECAPABILITYREQUESTFILTERNR_IE")
    if "uecapabilityenquiry-r8" in lowered:
        tokens.add("UECAPABILITYENQUIRY")
    if "sip register" in lowered or "message type: register" in lowered:
        tokens.add("SIP_REGISTER")
    if "401 unauthorized" in lowered:
        tokens.add("SIP_401_UNAUTHORIZED")
    if "200 ok" in lowered:
        tokens.add("SIP_200_OK")
    return tokens


def _infer_layer(header_message: str, body_text: str) -> str:
    header_token = normalize_token(header_message)
    has_rrc = "RRC" in header_token or "INFORMATIONTRANSFER" in header_token
    has_nas = "5GMM_" in body_text or "EMM_" in body_text or "Non-Access-Stratum" in body_text
    if has_rrc and has_nas:
        return "RRC + NAS"
    if has_rrc:
        return "RRC"
    if "MIB" in header_token or "SIB" in header_token:
        return "PHY / SI"
    if "SIP" in body_text or "IMS" in body_text:
        return "IMS / SIP"
    if has_nas:
        return "NAS"
    return "RRC" if header_message.startswith(("NR_", "ERRC_")) else "Other"


def _build_display_message(header_message: str, body_text: str) -> str:
    message_types = _extract_message_types(body_text)
    if not message_types:
        return header_message

    first_message = message_types[0]
    if header_message.lower().endswith(first_message.lower()):
        return header_message
    return f"{header_message} / {first_message}"


def _parse_event(header_match: re.Match[str], body_lines: list[str]) -> LogEvent:
    raw_message = header_match.group("message").strip()
    header_message = _clean_header_message(raw_message)
    body_text = "\n".join(body_lines)
    tokens = _build_tokens(header_message, body_text)
    return LogEvent(
        sequence=int(header_match.group("seq")),
        timestamp=header_match.group("timestamp"),
        module=header_match.group("module").strip(),
        direction=header_match.group("direction"),
        raw_message=raw_message,
        header_message=header_message,
        display_message=_build_display_message(header_message, body_text),
        layer=_infer_layer(header_message, body_text),
        body_lines=body_lines,
        body_text=body_text,
        search_blob=f"{header_message}\n{body_text}".lower(),
        tokens=tokens,
    )


def iter_log_events(binary_stream: BinaryIO):
    current_header = None
    current_body: list[str] = []

    while True:
        raw_line = binary_stream.readline()
        if not raw_line:
            break

        line = raw_line.decode("utf-8", errors="ignore").rstrip("\r\n")
        header_match = HEADER_PATTERN.match(line)
        if header_match:
            if current_header is not None:
                yield _parse_event(current_header, current_body)
            current_header = header_match
            current_body = []
            continue

        if current_header is not None:
            current_body.append(line)

    if current_header is not None:
        yield _parse_event(current_header, current_body)


def _event_matches(event: LogEvent, config: ProcedureConfig) -> bool:
    if any(token in event.tokens for token in config.match_tokens):
        return True
    return any(term.lower() in event.search_blob for term in config.body_terms)


def _parse_timestamp(value: str) -> datetime | None:
    try:
        return datetime.strptime(value, TIMESTAMP_FORMAT)
    except ValueError:
        return None


def _search(pattern: str, text: str, flags: int = 0) -> str | None:
    match = re.search(pattern, text, flags)
    if not match:
        return None
    if match.lastindex:
        return " ".join(group.strip() for group in match.groups() if group).strip()
    return match.group(0).strip()


def _extract_plmn(text: str) -> str | None:
    mcc = MCC_PATTERN.search(text)
    mnc = MNC_PATTERN.search(text)
    if not mcc or not mnc:
        return None
    mcc_name, mcc_code = mcc.groups()
    mnc_name, mnc_code = mnc.groups()
    return f"{mcc_code}-{mnc_code} ({mcc_name.strip()} / {mnc_name.strip()})"


def _extract_anchor(events: list[LogEvent]) -> str | None:
    for event in events:
        for pattern in CELL_PATTERNS:
            match = pattern.search(event.raw_message)
            if not match:
                continue
            if len(match.groups()) == 3:
                channel_label, channel, pci = match.groups()
                return f"{channel_label} {channel}, PCI {pci}"
            channel, pci = match.groups()
            return f"EARFCN {channel}, PCI {pci}"
    return None


def _collect_bands(text: str, label: str) -> str | None:
    values = sorted({int(value) for value in re.findall(label, text)})
    if not values:
        return None
    return ", ".join(str(value) for value in values)


def _extract_parameters(events: list[LogEvent], config: ProcedureConfig) -> pd.DataFrame:
    text = "\n".join(event.body_text for event in events)
    params: "OrderedDict[str, str]" = OrderedDict()
    params["Technology"] = config.technology
    params["Matched Events"] = str(len(events))

    if events:
        params["Start Time"] = events[0].timestamp
        params["End Time"] = events[-1].timestamp
        start_ts = _parse_timestamp(events[0].timestamp)
        end_ts = _parse_timestamp(events[-1].timestamp)
        if start_ts and end_ts:
            params["Duration (s)"] = f"{(end_ts - start_ts).total_seconds():.3f}"

    anchor = _extract_anchor(events)
    if anchor:
        params["Anchor / Cell"] = anchor

    plmn = _extract_plmn(text)
    if plmn:
        params["PLMN"] = plmn

    registration_type = _search(r"5GS registration type:\s*([a-zA-Z ]+?)\s*\(", text)
    if registration_type:
        params["Registration Type"] = registration_type

    amf_identifier = _search(r"amf-Identifier:\s*([0-9a-fA-F]+)", text)
    if amf_identifier:
        params["AMF Identifier"] = amf_identifier

    guami_type = _search(r"guami-Type:\s*([a-zA-Z]+)", text)
    if guami_type:
        params["GUAMI Type"] = guami_type

    guti = _search(
        r"AMF Region ID:\s*(\d+).*?AMF Set ID:\s*(\d+).*?AMF Pointer:\s*(\d+).*?5G-TMSI:\s*(\d+)",
        text,
        flags=re.S,
    )
    if guti:
        params["5G-GUTI"] = guti

    tracking_area = _search(r"TAC:\s*(\d+)", text)
    if tracking_area:
        params["Tracking Area"] = tracking_area

    slice_info = _search(
        r"Slice/service type \(SST\):\s*([^\n]+)\s+Slice differentiator \(SD\):\s*([^\n]+)",
        text,
        flags=re.S,
    )
    if slice_info:
        params["Allowed NSSAI"] = slice_info

    nr_bands = _collect_bands(text, r"bandNR:\s*(\d+)")
    if nr_bands:
        params["Requested NR Bands"] = nr_bands

    lte_bands = _collect_bands(text, r"FreqBandIndicator-r11:\s*(\d+)")
    if lte_bands:
        params["Requested LTE Bands"] = lte_bands

    nas_security = _search(
        r"NAS security algorithms(?:\s*-\s*[^\n]+)?\s+.*?Type of ciphering algorithm:\s*([^\n]+)\s+.*?Type of integrity protection algorithm:\s*([^\n]+)",
        text,
        flags=re.S,
    )
    if nas_security:
        params["NAS Security"] = nas_security

    rrc_security = _search(
        r"cipheringAlgorithm:\s*([^\n]+)\s+integrityProtAlgorithm:\s*([^\n]+)",
        text,
        flags=re.S,
    )
    if rrc_security:
        params["RRC Security"] = rrc_security

    ims_vops = _search(r"IMS voice over PS session indicator \(IMS VoPS\):\s*([^\n]+)", text)
    if ims_vops:
        params["IMS VoPS"] = ims_vops

    timer_3512 = _search(r"GPRS Timer 3 - T3512 value.*?GPRS Timer:\s*([^\n]+)", text, flags=re.S)
    if timer_3512:
        params["T3512"] = timer_3512

    timer_3502 = _search(r"GPRS Timer 2 - T3502 value.*?GPRS Timer:\s*([^\n]+)", text, flags=re.S)
    if timer_3502:
        params["T3502"] = timer_3502

    release_cause = _search(r"releaseCause:\s*([^\n]+)", text)
    if release_cause:
        params["Release Cause"] = release_cause

    redirect_info = _search(r"redirectInfo:\[(\d+)\]", "\n".join(event.raw_message for event in events))
    if redirect_info:
        params["Redirect Info"] = redirect_info

    t320 = _search(r"t320:\s*([^\n]+)", text)
    if t320:
        params["T320"] = t320

    detach_type = _search(r"Detach Type:\s*([^\n]+?)\s*\(", text)
    if detach_type:
        params["Detach Type"] = detach_type

    filtered_rows = []
    for parameter in config.parameter_focus:
        value = params.get(parameter)
        if value:
            filtered_rows.append(
                {
                    "Parameter": parameter,
                    "Value": value,
                    "Why it matters": PARAMETER_HELP.get(parameter, ""),
                }
            )

    if not filtered_rows:
        filtered_rows.append(
            {
                "Parameter": "Observation",
                "Value": "No key parameters could be extracted for the selected filter from the current log window.",
                "Why it matters": "The parser did not find enough procedure-specific markers in the uploaded file.",
            }
        )

    return pd.DataFrame(filtered_rows)


def _build_call_flow(events: list[LogEvent]) -> pd.DataFrame:
    rows = []
    for index, event in enumerate(events, start=1):
        arrow = "UE -> NW" if event.direction == "MS->NW" else "UE <- NW"
        rows.append(
            {
                "Step": index,
                "Timestamp": event.timestamp,
                "Layer": event.layer,
                "Direction": event.direction,
                "UE": event.display_message if event.direction == "MS->NW" else "",
                "Flow": arrow,
                "NW": event.display_message if event.direction == "NW->MS" else "",
                "Module": event.module,
            }
        )

    if not rows:
        rows.append(
            {
                "Step": 1,
                "Timestamp": "-",
                "Layer": "No match",
                "Direction": "-",
                "UE": "",
                "Flow": "No matching signalling flow found for this filter in the uploaded log.",
                "NW": "",
                "Module": "-",
            }
        )

    return pd.DataFrame(rows)


def _detect_issues(events: list[LogEvent], config: ProcedureConfig, parameters: pd.DataFrame) -> pd.DataFrame:
    issues: list[dict[str, str]] = []
    parameter_map = dict(zip(parameters["Parameter"], parameters["Value"]))
    token_positions: dict[str, int] = {}
    for index, event in enumerate(events):
        for token in event.tokens:
            token_positions.setdefault(token, index)

    for token, side in config.expected_sequence:
        position = token_positions.get(token)
        if position is None:
            issues.append(
                {
                    "Tag": side,
                    "Severity": "High",
                    "Issue": f"Expected signalling step `{token}` is missing for the selected procedure.",
                    "Evidence": "Mandatory step not found in filtered call flow.",
                }
            )

    for event in events:
        lower_blob = event.search_blob
        if "registration reject" in lower_blob or "attach reject" in lower_blob:
            issues.append(
                {
                    "Tag": "NW",
                    "Severity": "High",
                    "Issue": "The network rejected the registration / attach attempt.",
                    "Evidence": event.display_message,
                }
            )
        if "authentication failure" in lower_blob or "security mode reject" in lower_blob:
            issues.append(
                {
                    "Tag": "UE" if event.direction == "MS->NW" else "NW",
                    "Severity": "High",
                    "Issue": "Authentication or security setup did not complete cleanly.",
                    "Evidence": event.display_message,
                }
            )
        if "detach request" in lower_blob and config.technology.startswith("LTE"):
            issues.append(
                {
                    "Tag": "UE",
                    "Severity": "Medium",
                    "Issue": "A detach request is present, which can interrupt the LTE service procedure.",
                    "Evidence": event.display_message,
                }
            )
        if "releasecause: other" in lower_blob:
            issues.append(
                {
                    "Tag": "NW",
                    "Severity": "Medium",
                    "Issue": "RRC release cause is `other`, which is ambiguous and may hide a radio/network side interruption.",
                    "Evidence": event.display_message,
                }
            )

    ims_vops = parameter_map.get("IMS VoPS", "")
    if "Not supported" in ims_vops:
        issues.append(
            {
                "Tag": "NW",
                "Severity": "Medium",
                "Issue": "IMS voice over PS is marked as not supported, so IMS voice service may not come up after registration.",
                "Evidence": f"IMS VoPS: {ims_vops}",
            }
        )

    if "capability" in config.name.lower():
        nr_bands = parameter_map.get("Requested NR Bands", "")
        if nr_bands and "78" not in nr_bands and "5G" in config.name:
            issues.append(
                {
                    "Tag": "UE",
                    "Severity": "Medium",
                    "Issue": "Expected NR band 78 was not visible in the captured capability list.",
                    "Evidence": f"Requested NR Bands: {nr_bands}",
                }
            )

    if not issues:
        issues.append(
            {
                "Tag": "Info",
                "Severity": "Info",
                "Issue": "No unexpected issue was detected from the filtered parameters and signalling sequence.",
                "Evidence": "The observed flow matches the available procedure markers in this log.",
            }
        )

    issue_frame = pd.DataFrame(issues).drop_duplicates()
    severity_order = {"High": 0, "Medium": 1, "Low": 2, "Info": 3}
    issue_frame["severity_rank"] = issue_frame["Severity"].map(severity_order).fillna(9)
    issue_frame = issue_frame.sort_values(["severity_rank", "Tag", "Issue"]).drop(columns=["severity_rank"])
    return issue_frame.reset_index(drop=True)


def _build_description(config: ProcedureConfig, parameters: pd.DataFrame, issues: pd.DataFrame, events: list[LogEvent]) -> str:
    parameter_map = dict(zip(parameters["Parameter"], parameters["Value"]))
    lines = [
        f"Selected procedure: {config.name}",
        f"Procedure summary: {config.summary}",
    ]

    if events:
        lines.append(
            f"Observed signalling window: {events[0].timestamp} to {events[-1].timestamp} with {len(events)} matched events."
        )

    highlights = []
    for key in ("PLMN", "Registration Type", "Anchor / Cell", "NAS Security", "RRC Security", "IMS VoPS"):
        value = parameter_map.get(key)
        if value:
            highlights.append(f"{key}: {value}")
    if highlights:
        lines.append("Important parameters: " + "; ".join(highlights) + ".")

    actionable_issues = issues[issues["Severity"] != "Info"]
    if actionable_issues.empty:
        lines.append(
            "Problem assessment: No blocking issue was found in the filtered trace. The procedure appears complete for the visible signalling window."
        )
    else:
        descriptions = [
            f"[{row.Tag}] {row.Issue} Evidence: {row.Evidence}"
            for row in actionable_issues.itertuples(index=False)
        ]
        lines.append("Problem assessment: " + " ".join(descriptions))

    return "\n\n".join(lines)


def analyze_file(binary_stream: BinaryIO, procedure_name: str) -> AnalysisResult:
    config = PROCEDURE_CONFIGS[procedure_name]
    binary_stream.seek(0)

    matched_events = [event for event in iter_log_events(binary_stream) if _event_matches(event, config)]
    parameters = _extract_parameters(matched_events, config)
    call_flow = _build_call_flow(matched_events)
    issues = _detect_issues(matched_events, config, parameters)
    description = _build_description(config, parameters, issues, matched_events)

    return AnalysisResult(
        config=config,
        matched_events=matched_events,
        parameters=parameters,
        call_flow=call_flow,
        issues=issues,
        description=description,
    )
