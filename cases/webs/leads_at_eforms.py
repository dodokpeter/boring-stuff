# A parser for eForms notices (EU's UBL-based notice format) as Austrian
# contracting authorities publish them in their Kerndatenquellen on
# data.gv.at (issue #165): a call for tenders (ContractNotice) or a result
# (ContractAwardNotice). Only the fields leadsAT uses are read; a notice in
# another format, or one that isn't XML, raises NotEforms.

import xml.etree.ElementTree as ET

CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
EFAC = "http://data.europa.eu/p27/eforms-ubl-extension-aggregate-components/1"
NS = {"cbc": CBC, "cac": CAC, "efac": EFAC}

KINDS = {"ContractNotice": "tender", "ContractAwardNotice": "award"}


class NotEforms(Exception):
    """Not an eForms call for tenders or result notice."""


def parse(data):
    """A dict of the notice's fields, or raises NotEforms. `data` is the
    XML as bytes or text."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError as error:
        raise NotEforms(f"not valid XML ({error})") from None
    local = root.tag.split("}")[-1]
    if local not in KINDS or not root.tag.startswith("{urn:oasis:names:specification:ubl:schema:xsd:"):
        raise NotEforms(f"a {local} notice")
    names = organisations(root)
    parents = {child: parent for parent in root.iter() for child in parent}
    project = root.find("cac:ProcurementProject", NS)
    lots = root.findall("cac:ProcurementProjectLot", NS)
    notice = {
        "kind": KINDS[local],
        "id": text(root, "cbc:ID"),
        "folder": text(root, "cbc:ContractFolderID"),
        "issued": text(root, "cbc:IssueDate")[:10],
        "title": text(project, "cbc:Name"),
        "description": descriptions(project, lots),
        "cpv": unique(
            code.text.strip()
            for code in root.iter(f"{{{CBC}}}ItemClassificationCode")
            if code.get("listName") == "cpv" and code.text
        ),
        "places": unique(
            code.text.strip()
            for code in root.iter(f"{{{CBC}}}CountrySubentityCode")
            if code.get("listName") == "nuts" and code.text and in_project(parents, code)
        ),
        "deadline": soonest_deadline(root, parents),
        "procedure": text(root, "cac:TenderingProcess/cbc:ProcedureCode"),
        "buyer": buyer(root, names),
        "link": link(root),
        "value": "",
        "currency": "",
        "winners": [],
    }
    amount = first(root, ".//cac:RequestedTenderTotal/cbc:EstimatedOverallContractAmount")
    if amount is not None and amount.text:
        notice["value"], notice["currency"] = amount.text.strip(), amount.get("currencyID", "")
    if notice["kind"] == "award":
        notice["winners"] = winners(root, names)
    return notice


def text(element, path):
    found = element.find(path, NS) if element is not None else None
    return (found.text or "").strip() if found is not None and found.text else ""


def first(element, path):
    return element.find(path, NS)


def unique(values):
    return list(dict.fromkeys(values))


def descriptions(project, lots):
    parts = [text(project, "cbc:Description")]
    for lot in lots:
        lot_text = text(lot, "cac:ProcurementProject/cbc:Description")
        if lot_text and not any(lot_text in part for part in parts):
            parts.append(lot_text)
    return " ".join(part for part in parts if part)


def in_project(parents, element):
    """A NUTS code of the place of performance, not of an organisation's address."""
    node = element
    while node in parents:
        node = parents[node]
        if node.tag == f"{{{CAC}}}RealizedLocation":
            return True
        if node.tag == f"{{{EFAC}}}Organization":
            return False
    return False


DEADLINE_PERIODS = {f"{{{CAC}}}TenderSubmissionDeadlinePeriod", f"{{{CAC}}}ParticipationRequestReceptionPeriod"}


def soonest_deadline(root, parents):
    dates = [
        end.text.strip()[:10]
        for end in root.iter(f"{{{CBC}}}EndDate")
        if end.text and end in parents and parents[end].tag in DEADLINE_PERIODS
    ]
    return min(dates) if dates else ""


def organisations(root):
    """{ORG-1234: name} of every organisation in the notice."""
    names = {}
    for company in root.iter(f"{{{EFAC}}}Company"):
        org_id = text(company, "cac:PartyIdentification/cbc:ID")
        name = text(company, "cac:PartyName/cbc:Name")
        if org_id and name:
            names[org_id] = name
    return names


def buyer(root, names):
    ids = [
        text(party, "cac:PartyIdentification/cbc:ID") for party in root.findall("cac:ContractingParty/cac:Party", NS)
    ]
    return "; ".join(unique(names.get(org_id, "") for org_id in ids if names.get(org_id)))


def link(root):
    for uri in root.iter(f"{{{CBC}}}URI"):
        if uri.text and uri.text.strip().startswith("http"):
            return uri.text.strip()
    return text(root, "cac:ContractingParty/cbc:BuyerProfileURI")


def winners(root, names):
    """[(winner name, value, currency)] of the tenders that won, one per
    winning tender; the value is the tender's payable amount ("" if none)."""
    result = root.find(".//efac:NoticeResult", NS)
    if result is None:
        return []
    parties = {}
    for party in result.findall("efac:TenderingParty", NS):
        parties[text(party, "cbc:ID")] = [text(t, "cbc:ID") for t in party.findall("efac:Tenderer", NS)]
    tenders = {}
    for tender in result.findall("efac:LotTender", NS):
        amount = first(tender, "cac:LegalMonetaryTotal/cbc:PayableAmount")
        value = (amount.text or "").strip() if amount is not None else ""
        currency = amount.get("currencyID", "") if amount is not None else ""
        tenders[text(tender, "cbc:ID")] = (text(tender, "efac:TenderingParty/cbc:ID"), value, currency)
    found = []
    for lot in result.findall("efac:LotResult", NS):
        if text(lot, "cbc:TenderResultCode") != "selec-w":
            continue
        for tender_ref in lot.findall("efac:LotTender", NS):
            party, value, currency = tenders.get(text(tender_ref, "cbc:ID"), ("", "", ""))
            for org_id in parties.get(party, []):
                if names.get(org_id):
                    found.append((names[org_id], value, currency))
    return found
