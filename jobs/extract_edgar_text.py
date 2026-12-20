# jobs/extract_edgar_text.py
"""
Offline EDGAR Text Extractor.
Pulls 10-K/10-Q MD&A and Risk Factors directly from SEC EDGAR.
Bypasses Neon completely. Saves to local Layer A Text snapshot.
"""
import os
import time
import requests
from bs4 import BeautifulSoup

EDGAR_BASE = "https://www.sec.gov/Archives/edgar/data"
HEADERS = {"User-Agent": "ASYM-X Research Engine contact@example.com"}
OUT_DIR = "layer_a_text"

def get_filing_html(cik, accession):
    """Fetches the primary document HTML from EDGAR."""
    acc_clean = accession.replace("-", "")
    url = f"{EDGAR_BASE}/{cik}/{acc_clean}/{accession}.htm"
    response = requests.get(url, headers=HEADERS)
    time.sleep(0.1) # Respect 10 req/sec limit
    return response.text if response.status_code == 200 else None

def extract_mda_and_risks(html_content):
    """Parses HTML to extract MD&A and Risk Factors sections."""
    soup = BeautifulSoup(html_content, 'html.parser')
    text = soup.get_text(separator='\n', strip=True)
    
    # Simplified extraction logic (production version will use regex/XBRL tags)
    mda_start = text.find("MANAGEMENT'S DISCUSSION AND ANALYSIS")
    risk_start = text.find("RISK FACTORS")
    
    mda_text = text[mda_start:mda_start+5000] if mda_start != -1 else "NOT FOUND"
    risk_text = text[risk_start:risk_start+5000] if risk_start != -1 else "NOT FOUND"
    
    return {"mda": mda_text, "risks": risk_text}

def process_company(cik, ticker, accession):
    html = get_filing_html(cik, accession)
    if not html:
        return
        
    extracted = extract_mda_and_risks(html)
    
    os.makedirs(os.path.join(OUT_DIR, ticker), exist_ok=True)
    with open(os.path.join(OUT_DIR, ticker, f"{accession}_text.json"), "w") as f:
        import json
        json.dump(extracted, f, indent=2)
