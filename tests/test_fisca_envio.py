"""
test_fisca_envio.py — El enlace de cuota sindical por correo a las empresas
(fisca_envio.py), con datos inventados: sin base, sin red y sin servidor de correo.

    python tests/test_fisca_envio.py
"""
from __future__ import annotations

import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
for k in ("SIND_DB_USER", "SIND_DB_PASS", "SIND_SECRET_KEY"):
    os.environ.setdefault(k, "prueba")

import fisca_envio as E   # noqa: E402

fallos = []


def ok(cond, txt):
    print(("  OK   " if cond else "  FALLA ") + txt)
    if not cond:
        fallos.append(txt)


DE = {"nombre": "AEDA - Cuota Sindical", "email": E.REMITENTE, "responder_a": None}
EMP = {"id": 1, "razon_social": "ADUANA & {cuit}\nHNOS S.A.", "CUIT": 30712345671}
URL = "https://aeda.example/empresas/abc123"

print("El correo")
d = E.datos_de(EMP, URL)
m = E.armar_mensaje(E.ASUNTO, E.CUERPO, d, ["a@x.com", "b@x.com"], DE)
txt = m.get_body(("plain",)).get_content()
htm = m.get_body(("html",)).get_content()
ok(m["To"] == "a@x.com, b@x.com" and E.REMITENTE in m["From"], "de la cuenta de cuota sindical, a los correos de la empresa")
ok("30-71234567-1" in m["Subject"] and "\n" not in m["Subject"], "el CUIT en el asunto, en una línea")
ok("ADUANA & {cuit} HNOS S.A." in m["Subject"], "la razón social no se vuelve a interpretar")
ok(URL in txt and URL + "/instructivo.pdf" in txt, "su enlace y el instructivo")
ok(f'<a href="{URL}">' in htm and "&amp;" in htm, "en HTML el enlace se abre y la razón social va escapada")
ok(not any(x in E.completar(E.CUERPO, d).replace(d["razon_social"], "") for x in E.DATOS), "no queda ningún dato sin reemplazar")

print("El texto que se edita")
ok(not E.revisar_texto(E.ASUNTO, E.CUERPO), "el propuesto vale")
ok(E.revisar_texto("Aviso", "Sin enlace"), "sin {enlace} no se guarda")
ok(E.revisar_texto("{enlace}", E.CUERPO), "el enlace no va en el asunto")
ok(E.revisar_texto("", ""), "vacío no se guarda")

print("Cómo salió")
ok(E.resultado({"estado": "ok", "error": None}, ["a@x.com"]) == "ok", "enviado")
ok(E.resultado({"estado": "error", "error": "a@x.com: 550 no existe"}, ["a@x.com", "b@x.com"]) == "parcial", "una rechazada de dos: en parte")
ok(E.resultado({"estado": "error", "error": "a@x.com: 550 no existe"}, ["a@x.com"]) == "error", "la única rechazada: error")

print("A quién")
base = {"id": 1, "emails": ["a@x.com"], "envio": None}
ok(E.se_puede_mandar(base), "con correo y sin envío")
ok(not E.se_puede_mandar(dict(base, emails=[])), "sin correo no")
ok(not E.se_puede_mandar(dict(base, envio={"estado": "ok"})), "a la que ya le llegó no se le repite")
ok(E.se_puede_mandar(dict(base, envio={"estado": "error"})), "a la que falló, sí")

print()
print("FALLAS: " + ", ".join(fallos) if fallos else "Todo bien.")
sys.exit(1 if fallos else 0)
