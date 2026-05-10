from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import httpx
import xml.etree.ElementTree as ET
import os
from dotenv import load_dotenv

load_dotenv()

app = FastAPI(title="Domain Automation API")

# ── Configuración ──────────────────────────────────────────────
NC_API_KEY   = os.getenv("NC_API_KEY")
NC_USERNAME  = os.getenv("NC_USERNAME")
NC_CLIENT_IP = os.getenv("NC_CLIENT_IP")   # 141.227.129.208
GHL_API_KEY  = os.getenv("GHL_API_KEY")

NC_BASE = "https://api.namecheap.com/xml.response"

GHL_DNS_RECORDS = [
    {"hostname": "@",    "type": "A",     "address": "35.185.14.82"},
    {"hostname": "www",  "type": "CNAME", "address": "proxy.gohighlevel.com"},
]


# ── Helpers Namecheap ──────────────────────────────────────────
def nc_params(command: str, extra: dict = {}) -> dict:
    return {
        "ApiUser":  NC_USERNAME,
        "ApiKey":   NC_API_KEY,
        "UserName": NC_USERNAME,
        "ClientIp": NC_CLIENT_IP,
        "Command":  command,
        **extra
    }

def nc_parse(xml_text: str):
    root = ET.fromstring(xml_text)
    ns = {"nc": "http://api.namecheap.com/xml.response"}
    status = root.attrib.get("Status")
    if status == "ERROR":
        errors = root.findall(".//nc:Error", ns) or root.findall(".//Error")
        msg = errors[0].text if errors else "Error desconocido de Namecheap"
        raise HTTPException(status_code=400, detail=msg)
    return root, ns


# ── Endpoints ─────────────────────────────────────────────────

@app.get("/")
def root():
    return {"status": "ok", "service": "Domain Automation API"}


@app.get("/check")
async def check_domain(domain: str):
    """
    Comprueba si un dominio está disponible.
    Ej: GET /check?domain=micliente.com
    """
    async with httpx.AsyncClient() as client:
        r = await client.get(NC_BASE, params=nc_params(
            "namecheap.domains.check",
            {"DomainList": domain}
        ))

    root, ns = nc_parse(r.text)
    result = root.find(".//nc:DomainCheckResult", ns) \
          or root.find(".//DomainCheckResult")

    available = result.attrib.get("Available", "false").lower() == "true"
    return {
        "domain":    domain,
        "available": available
    }


@app.get("/suggest")
async def suggest_domains(name: str, tlds: str = "com,net,org,co"):
    """
    Comprueba disponibilidad de un nombre con varios TLDs.
    Ej: GET /suggest?name=micliente&tlds=com,net,co
    Devuelve lista de disponibles ordenados por preferencia.
    """
    tld_list    = [t.strip() for t in tlds.split(",")]
    domain_list = [f"{name}.{tld}" for tld in tld_list]

    async with httpx.AsyncClient() as client:
        r = await client.get(NC_BASE, params=nc_params(
            "namecheap.domains.check",
            {"DomainList": ",".join(domain_list)}
        ))

    root, ns = nc_parse(r.text)
    results = root.findall(".//nc:DomainCheckResult", ns) \
           or root.findall(".//DomainCheckResult")

    available = [
        {
            "domain":    el.attrib["Domain"],
            "available": el.attrib.get("Available", "false").lower() == "true",
            "price_usd": el.attrib.get("PremiumRegistrationPrice", "~10")
        }
        for el in results
    ]

    return {
        "name":      name,
        "options":   available,
        "available": [d for d in available if d["available"]]
    }


class BuyRequest(BaseModel):
    domain:       str
    ghl_location: str          # ID de la subcuenta en GHL
    # Datos del registrante (puedes poner los tuyos por defecto)
    first_name:   str = "Admin"
    last_name:    str = "Admin"
    address:      str = "123 Main St"
    city:         str = "Miami"
    state:        str = "FL"
    zip:          str = "33101"
    country:      str = "US"
    phone:        str = "+1.3051234567"
    email:        str = os.getenv("DEFAULT_EMAIL", "admin@example.com")


@app.post("/buy")
async def buy_and_connect(req: BuyRequest):
    """
    Compra el dominio en Namecheap y lo conecta a una subcuenta de GHL.
    """
    sld, tld = req.domain.rsplit(".", 1)

    # 1. Comprar dominio
    async with httpx.AsyncClient() as client:
        r = await client.get(NC_BASE, params=nc_params(
            "namecheap.domains.create",
            {
                "DomainName":           req.domain,
                "Years":                "1",
                "RegistrantFirstName":  req.first_name,
                "RegistrantLastName":   req.last_name,
                "RegistrantAddress1":   req.address,
                "RegistrantCity":       req.city,
                "RegistrantStateProvince": req.state,
                "RegistrantPostalCode": req.zip,
                "RegistrantCountry":    req.country,
                "RegistrantPhone":      req.phone,
                "RegistrantEmailAddress": req.email,
                # Copia para Tech y Admin
                "TechFirstName":        req.first_name,
                "TechLastName":         req.last_name,
                "TechAddress1":         req.address,
                "TechCity":             req.city,
                "TechStateProvince":    req.state,
                "TechPostalCode":       req.zip,
                "TechCountry":          req.country,
                "TechPhone":            req.phone,
                "TechEmailAddress":     req.email,
                "AdminFirstName":       req.first_name,
                "AdminLastName":        req.last_name,
                "AdminAddress1":        req.address,
                "AdminCity":            req.city,
                "AdminStateProvince":   req.state,
                "AdminPostalCode":      req.zip,
                "AdminCountry":         req.country,
                "AdminPhone":           req.phone,
                "AdminEmailAddress":    req.email,
                "AuxBillingFirstName":  req.first_name,
                "AuxBillingLastName":   req.last_name,
                "AuxBillingAddress1":   req.address,
                "AuxBillingCity":       req.city,
                "AuxBillingStateProvince": req.state,
                "AuxBillingPostalCode": req.zip,
                "AuxBillingCountry":    req.country,
                "AuxBillingPhone":      req.phone,
                "AuxBillingEmailAddress": req.email,
            }
        ))

    nc_parse(r.text)  # lanza error si falla

    # 2. Configurar DNS en Namecheap (apuntar a GHL)
    dns_params: dict = nc_params(
        "namecheap.domains.dns.setHosts",
        {"SLD": sld, "TLD": tld}
    )
    for i, record in enumerate(GHL_DNS_RECORDS, start=1):
        dns_params[f"HostName{i}"] = record["hostname"]
        dns_params[f"RecordType{i}"] = record["type"]
        dns_params[f"Address{i}"] = record["address"]
        dns_params[f"TTL{i}"] = "1800"

    async with httpx.AsyncClient() as client:
        r2 = await client.get(NC_BASE, params=dns_params)
    nc_parse(r2.text)

    # 3. Conectar dominio a subcuenta GHL
    async with httpx.AsyncClient() as client:
        ghl_r = await client.post(
            f"https://services.leadconnectorhq.com/locations/{req.ghl_location}/customDomains",
            headers={
                "Authorization": f"Bearer {GHL_API_KEY}",
                "Version": "2021-07-28",
                "Content-Type": "application/json"
            },
            json={"domain": req.domain}
        )

    if ghl_r.status_code not in (200, 201):
        raise HTTPException(
            status_code=502,
            detail=f"Dominio comprado y DNS configurados, pero error en GHL: {ghl_r.text}"
        )

    return {
        "success":      True,
        "domain":       req.domain,
        "ghl_location": req.ghl_location,
        "message":      f"✅ {req.domain} comprado, DNS configurados y conectado a GHL"
    }
