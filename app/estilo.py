"""Identidad visual de Ontara (C&M LABS) para la app de Streamlit.

Todo lo visual vive aquí para que las pantallas solo llamen funciones con nombre de negocio:
`aplicar()`, `marca_lateral()`, `encabezado()`, `indicadores()`, `pie()`.

Las fuentes (Inter, Source Serif 4 y JetBrains Mono, licencia SIL OFL) van dentro del repositorio
(`app/fuentes/`) y se incrustan en la página: la app no llama a Google Fonts ni a ningún CDN, así que
ningún tercero se entera de quién la abre.
"""
from __future__ import annotations

import base64
from functools import lru_cache
from html import escape
from pathlib import Path

import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

FUENTES = Path(__file__).resolve().parent / "fuentes"

# Paleta: tinta (confianza), verde profundo (acción), dorado (cliente clave), papel (calma).
TINTA, TINTA_2 = "#0E1A2B", "#1F3A5F"
VERDE, VERDE_SUAVE = "#0F6B5C", "#E4F1ED"
DORADO = "#A8844A"
RIESGO, ALERTA, BIEN = "#B42318", "#B54708", "#067647"
GRIS = "#5B6676"
SERIE = [VERDE, TINTA_2, DORADO, RIESGO, GRIS, "#3E8E7E", "#7A93B8"]

LOGO = (
    '<svg viewBox="0 0 40 40" width="{t}" height="{t}" aria-hidden="true">'
    '<rect width="40" height="40" rx="10" fill="#0F6B5C"/>'
    '<circle cx="20" cy="20" r="10.5" fill="none" stroke="#F7F6F2" stroke-width="2.6"/>'
    '<path d="M20 14.2 25.8 20 20 25.8 14.2 20Z" fill="#E6CF9F"/>'
    "</svg>"
)

CANDADO = ('<svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path fill="currentColor" '
           'd="M12 2a5 5 0 0 0-5 5v3H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8a2 2 0 0 0-2-2h-1V7a5 5 0 '
           '0 0-5-5Zm-3 8V7a3 3 0 1 1 6 0v3H9Z"/></svg>')


@lru_cache(maxsize=1)
def _fuentes_css() -> str:
    def cara(familia: str, archivo: str, pesos: str) -> str:
        datos = base64.b64encode((FUENTES / archivo).read_bytes()).decode()
        return (f"@font-face{{font-family:'{familia}';font-style:normal;font-weight:{pesos};font-display:swap;"
                f"src:url(data:font/woff2;base64,{datos}) format('woff2');}}")
    return (cara("Inter", "inter.woff2", "100 900") + cara("Source Serif 4", "source-serif-4.woff2", "200 900")
            + cara("JetBrains Mono", "jetbrains-mono.woff2", "100 800"))


CSS = """
:root{
  --tinta:#0E1A2B; --tinta-2:#1F3A5F; --papel:#F7F6F2; --tarjeta:#FFFFFF; --linea:#E2DED3; --linea-2:#ECE9E1;
  --texto:#14202E; --gris:#5B6676; --verde:#0F6B5C; --verde-suave:#E4F1ED; --dorado:#A8844A;
  --riesgo:#B42318; --alerta:#B54708; --bien:#067647;
  --sombra:0 1px 2px rgba(14,26,43,.04),0 4px 16px -6px rgba(14,26,43,.08);
}
html,body,[class*="st-"]{font-feature-settings:"cv11","ss01";}
.stApp{background:var(--papel);}
/* Encabezado de Streamlit: discreto */
header[data-testid="stHeader"]{background:transparent;height:2.6rem;}
[data-testid="stMainBlockContainer"]{padding-top:2.2rem;padding-bottom:5rem;max-width:1280px;}
h1,h2,h3,[data-testid="stHeading"] *{font-family:'Source Serif 4',Georgia,serif;letter-spacing:-.01em;color:var(--tinta);}
[data-testid="stHeading"] h2{font-size:1.6rem;font-weight:600;} [data-testid="stHeading"] h3{font-size:1.3rem;font-weight:600;}
[data-testid="stCaptionContainer"]{color:var(--gris);}
code{font-size:.86em;}

/* ---------- Barra lateral ---------- */
[data-testid="stSidebar"]{border-right:1px solid #24364F;}
[data-testid="stSidebar"] > div:first-child{background:linear-gradient(180deg,#0E1A2B 0%,#0B1624 100%);}
[data-testid="stSidebarContent"]{padding-top:.4rem;}
.on-marca{display:flex;align-items:center;gap:.7rem;margin:.2rem 0 1.4rem;}
.on-marca .nombre{font-family:'Source Serif 4',Georgia,serif;font-size:1.45rem;font-weight:600;color:#F7F6F2;
  line-height:1;letter-spacing:-.01em;}
.on-marca .firma{font-size:.66rem;letter-spacing:.16em;text-transform:uppercase;color:#8FA3BA;margin-top:.3rem;}
.on-empresa{border:1px solid #24364F;background:rgba(255,255,255,.03);border-radius:10px;padding:.7rem .8rem;
  margin-bottom:1.1rem;}
.on-empresa .eti{font-size:.64rem;letter-spacing:.14em;text-transform:uppercase;color:#8FA3BA;}
.on-empresa .val{color:#F1F4F7;font-weight:600;font-size:.92rem;margin-top:.15rem;line-height:1.3;}
.on-seccion{font-size:.64rem;letter-spacing:.16em;text-transform:uppercase;color:#7D91A8;margin:.2rem 0 .35rem .2rem;}
/* Menú: el radio se ve como navegación */
[data-testid="stSidebar"] [role="radiogroup"]{gap:2px;}
[data-testid="stSidebar"] [role="radiogroup"] label{width:100% !important;box-sizing:border-box;padding:.52rem .7rem;border-radius:8px;margin:0;
  border-left:2px solid transparent;transition:background .15s ease;}
[data-testid="stSidebar"] [role="radiogroup"] label:hover{background:rgba(255,255,255,.05);}
[data-testid="stSidebar"] [data-testid="stElementContainer"]:has([data-testid="stRadio"]),[data-testid="stSidebar"] [data-testid="stRadio"],[data-testid="stSidebar"] [role="radiogroup"] > div{width:100% !important;}
[data-testid="stSidebar"] [role="radiogroup"]{width:100%;display:flex;flex-direction:column;align-items:stretch;}
[data-testid="stSidebar"] [data-testid="stRadioOption"] > div > div:first-child{display:none;}
[data-testid="stSidebar"] [role="radiogroup"] label p{font-size:.9rem;color:#C6D0DB;}
[data-testid="stSidebar"] [role="radiogroup"] label[data-selected="true"]{background:rgba(95,194,174,.12);
  border-left-color:#5FC2AE;}
[data-testid="stSidebar"] [role="radiogroup"] label[data-selected="true"] p{color:#FFFFFF;font-weight:600;}
.on-sesion{display:flex;align-items:center;gap:.65rem;margin:1.3rem 0 .6rem;padding-top:1rem;border-top:1px solid #24364F;}
.on-sesion .ini{width:32px;height:32px;border-radius:50%;background:#1F3A5F;color:#E6CF9F;display:flex;
  align-items:center;justify-content:center;font-weight:600;font-size:.8rem;}
.on-sesion .usr{color:#E8ECF1;font-size:.86rem;font-weight:600;line-height:1.2;}
.on-sesion .rol{color:#8FA3BA;font-size:.74rem;}
.on-garantias{margin-top:.9rem;border:1px solid #24364F;border-radius:10px;padding:.75rem .8rem;background:rgba(95,194,174,.05);}
.on-garantias .tit{display:flex;align-items:center;gap:.4rem;color:#9FDCCF;font-size:.68rem;letter-spacing:.14em;
  text-transform:uppercase;font-weight:600;margin-bottom:.45rem;}
.on-garantias ul{list-style:none;margin:0;padding:0;}
.on-garantias li{color:#B8C4D1;font-size:.78rem;line-height:1.35;padding:.22rem 0 .22rem 1rem;position:relative;}
.on-garantias li::before{content:"";position:absolute;left:0;top:.62rem;width:6px;height:6px;border-radius:50%;
  background:#5FC2AE;}
.on-aviso{margin-top:.8rem;border:1px solid rgba(230,207,159,.35);background:rgba(230,207,159,.08);color:#E6CF9F;
  border-radius:10px;padding:.65rem .8rem;font-size:.78rem;line-height:1.4;}
[data-testid="stSidebar"] [data-testid="stBaseButton-secondary"]{background:transparent;color:#C6D0DB;
  border-color:#2C4260;width:100%;}

/* ---------- Encabezado de página ---------- */
.on-cabeza{display:flex;justify-content:space-between;align-items:flex-end;gap:1.5rem;flex-wrap:wrap;
  padding-bottom:1.1rem;margin-bottom:1.3rem;border-bottom:1px solid var(--linea);}
.on-cabeza .ceja{font-size:.7rem;letter-spacing:.16em;text-transform:uppercase;color:var(--verde);font-weight:600;
  margin-bottom:.45rem;}
.on-cabeza h1{font-family:'Source Serif 4',Georgia,serif;font-size:2.15rem;font-weight:600;margin:0;padding:0;
  line-height:1.1;color:var(--tinta);}
.on-cabeza .sub{color:var(--gris);font-size:.95rem;margin-top:.45rem;max-width:62ch;line-height:1.5;}
.on-sello{display:inline-flex;align-items:center;gap:.4rem;font-size:.74rem;color:var(--tinta-2);
  background:var(--tarjeta);border:1px solid var(--linea);border-radius:999px;padding:.32rem .75rem;white-space:nowrap;}
.on-sello b{font-weight:600;}

/* ---------- Indicadores ---------- */
.on-kpis{display:grid;grid-template-columns:repeat(var(--cols,4),minmax(0,1fr));gap:.75rem;margin:.2rem 0 1.4rem;}
.on-kpi{background:var(--tarjeta);border:1px solid var(--linea);border-radius:12px;padding:.95rem 1rem .9rem;
  box-shadow:var(--sombra);position:relative;overflow:hidden;}
.on-kpi::before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--acento,var(--verde));}
.on-kpi .eti{font-size:.7rem;letter-spacing:.1em;text-transform:uppercase;color:var(--gris);font-weight:600;}
.on-kpi .val{font-size:1.45rem;font-weight:650;color:var(--tinta);
  margin-top:.35rem;letter-spacing:-.02em;font-variant-numeric:tabular-nums;}
.on-kpi .det{font-size:.78rem;color:var(--gris);margin-top:.2rem;line-height:1.35;}

/* ---------- Tarjetas de Streamlit ---------- */
[data-testid="stExpander"] details{background:var(--tarjeta);border:1px solid var(--linea);border-radius:12px;
  box-shadow:var(--sombra);transition:border-color .15s ease,box-shadow .15s ease;}
[data-testid="stExpander"] details:hover{border-color:#C9D6D2;}
[data-testid="stExpander"] details[open]{border-color:#BFD8D1;}
[data-testid="stExpander"] summary{padding:.8rem 1rem;}
[data-testid="stExpander"] summary p{font-size:.92rem;line-height:1.45;}
[data-testid="stExpander"] summary:hover svg{color:var(--verde);}
[data-testid="stMetric"]{background:var(--tarjeta);border:1px solid var(--linea-2);border-radius:10px;padding:.7rem .85rem;}
[data-testid="stMetricLabel"] p{font-size:.72rem;letter-spacing:.06em;text-transform:uppercase;color:var(--gris);font-weight:600;}
[data-testid="stMetricValue"]{font-size:1.3rem;font-weight:650;
  color:var(--tinta);font-variant-numeric:tabular-nums;}
[data-testid="stDataFrame"]{border:1px solid var(--linea);border-radius:10px;overflow:hidden;}
[data-testid="stAlert"]{border-radius:10px;}
[data-testid="stBaseButton-primary"]{box-shadow:0 1px 2px rgba(15,107,92,.25);font-weight:600;}
[data-testid="stTabs"] [role="tab"] p{font-weight:500;}

/* ---------- Pie ---------- */
.on-pie{margin-top:3rem;padding-top:1rem;border-top:1px solid var(--linea);display:flex;justify-content:space-between;
  gap:1rem;flex-wrap:wrap;font-size:.74rem;color:var(--gris);}
.on-pie .conf{display:inline-flex;align-items:center;gap:.4rem;color:var(--tinta-2);font-weight:600;letter-spacing:.08em;
  text-transform:uppercase;font-size:.66rem;}

/* ---------- Ingreso ---------- */
.on-ingreso{background:linear-gradient(160deg,#0E1A2B 0%,#13253C 70%,#0F2E33 100%);border-radius:18px;padding:2.4rem 2.2rem;
  color:#E8ECF1;min-height:520px;display:flex;flex-direction:column;justify-content:space-between;}
.on-ingreso h1{font-family:'Source Serif 4',Georgia,serif;color:#F7F6F2;font-size:2.3rem;line-height:1.12;font-weight:600;
  margin:1.6rem 0 .8rem;}
.on-ingreso p{color:#B8C4D1;font-size:.98rem;line-height:1.55;max-width:44ch;}
.on-ingreso .pilares{display:grid;grid-template-columns:1fr;gap:.7rem;margin-top:1.6rem;}
.on-ingreso .pilar{border-top:1px solid #2A3F5C;padding-top:.7rem;}
.on-ingreso .pilar b{color:#F1F4F7;font-size:.88rem;display:block;}
.on-ingreso .pilar span{color:#9AABBD;font-size:.8rem;line-height:1.45;display:block;margin-top:.15rem;}
.stApp [data-testid="stTextInputRootElement"],.stApp [data-testid="stMain"] [data-baseweb="select"] > div,.stApp [data-testid="stDateInputField"]{background:#FFFFFF;}
.on-ingreso-form h2{font-family:'Source Serif 4',Georgia,serif;font-size:1.6rem;margin:2.4rem 0 .3rem;}
.on-ingreso-form p{color:var(--gris);font-size:.9rem;}
@media (max-width:900px){.on-kpis{grid-template-columns:repeat(2,minmax(0,1fr));}}
@media (max-width:640px){.on-cabeza h1{font-size:1.7rem;}.on-ingreso{min-height:auto;padding:1.6rem 1.3rem;}}
"""


def aplicar():
    """Fuentes propias, CSS de marca y plantilla de gráficos. Llamar una vez, justo después de set_page_config."""
    st.html(f"<style>{_fuentes_css()}{CSS}</style>")
    _plantilla_graficos()


@lru_cache(maxsize=1)
def _plantilla_graficos():
    pio.templates["ontara"] = go.layout.Template(layout=go.Layout(
        font=dict(family="Inter, system-ui, sans-serif", color="#14202E", size=13),
        colorway=SERIE, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(gridcolor="#ECE9E1", linecolor="#E2DED3", zerolinecolor="#E2DED3"),
        yaxis=dict(gridcolor="#ECE9E1", linecolor="#E2DED3", zerolinecolor="#E2DED3"),
        hoverlabel=dict(bgcolor="#0E1A2B", font=dict(color="#F7F6F2", family="Inter")),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0)))
    pio.templates.default = "plotly_white+ontara"


def _iniciales(usuario: str) -> str:
    partes = [p for p in usuario.replace(".", " ").replace("@", " ").split() if p]
    return "".join(p[0] for p in partes[:2]).upper() or "·"


def marca_lateral(empresa: str):
    st.markdown(
        f'<div class="on-marca">{LOGO.format(t=36)}<div><div class="nombre">Ontara</div>'
        f'<div class="firma">por C&amp;M LABS</div></div></div>'
        f'<div class="on-empresa"><div class="eti">Espacio de trabajo</div><div class="val">{escape(empresa)}</div></div>'
        f'<div class="on-seccion">Menú</div>', unsafe_allow_html=True)


def sesion_lateral(usuario: str, rol: str, demo: bool, anonimiza: bool):
    rol_txt = {"gerente": "Gerente", "lider": "Líder"}.get(rol, rol.capitalize())
    garantias = ["Cada cifra sale de reglas auditables, no de la IA",
                 "Cada decisión guarda su evidencia y quién la aprobó",
                 "Bitácora de accesos, incluidos los intentos fallidos",
                 "Una base de datos aislada por empresa"]
    if anonimiza:
        garantias.insert(1, "Nombres y NIT viajan seudonimizados al asistente")
    html = (f'<div class="on-sesion"><div class="ini">{escape(_iniciales(usuario))}</div><div>'
            f'<div class="usr">{escape(usuario)}</div><div class="rol">{rol_txt}</div></div></div>'
            f'<div class="on-garantias"><div class="tit">{CANDADO} Entorno protegido</div><ul>'
            + "".join(f"<li>{g}</li>" for g in garantias) + "</ul></div>")
    if demo:
        html += ('<div class="on-aviso"><b>Modo demostración.</b> Sin ingreso con usuario. Configura '
                 'ONTARA_USUARIOS antes de cargar datos reales.</div>')
    st.markdown(html, unsafe_allow_html=True)


def encabezado(titulo: str, subtitulo: str = "", ceja: str = "", sello: str = ""):
    """Título de página con ceja (sección), descripción y un sello a la derecha (p. ej. fecha de corte)."""
    der = f'<div class="on-sello">{CANDADO}{sello}</div>' if sello else ""
    st.markdown(
        f'<div class="on-cabeza"><div>' + (f'<div class="ceja">{escape(ceja)}</div>' if ceja else "")
        + f'<h1>{escape(titulo)}</h1>' + (f'<div class="sub">{escape(subtitulo)}</div>' if subtitulo else "")
        + f"</div>{der}</div>", unsafe_allow_html=True)


def indicadores(items: list[tuple]):
    """Fila de indicadores. Cada item: (etiqueta, valor, detalle[, color de acento])."""
    tarjetas = []
    for it in items:
        eti, val, det = it[:3]
        acento = it[3] if len(it) > 3 else VERDE
        tarjetas.append(f'<div class="on-kpi" style="--acento:{acento}"><div class="eti">{escape(eti)}</div>'
                        f'<div class="val">{escape(str(val))}</div><div class="det">{escape(det)}</div></div>')
    n = len(tarjetas)
    cols = n if n <= 4 else -(-n // 2)
    st.markdown(f'<div class="on-kpis" style="--cols:{cols}">{"".join(tarjetas)}</div>', unsafe_allow_html=True)


def pie(empresa: str):
    st.markdown(
        f'<div class="on-pie"><span class="conf">{CANDADO} Confidencial · Uso interno de {escape(empresa)}</span>'
        '<span>Ontara · C&amp;M LABS · Las cifras salen de reglas versionadas; la IA solo explica.</span></div>',
        unsafe_allow_html=True)


def ingreso_panel():
    """Panel de marca de la pantalla de ingreso (columna izquierda)."""
    pilares = [("Tus datos, en tu propio espacio", "Una base de datos por empresa. Al asistente solo le llegan cifras ya calculadas, con nombres seudonimizados."),
               ("Cifras verificables", "Cada recomendación muestra la regla, la versión y el reporte de origen."),
               ("Trazabilidad completa", "Quién entró, quién aprobó y qué pasó después, con fecha y hora.")]
    st.markdown(
        f'<div class="on-ingreso"><div><div class="on-marca">{LOGO.format(t=40)}<div><div class="nombre">Ontara</div>'
        '<div class="firma">por C&amp;M LABS</div></div></div>'
        '<h1>Decisiones claras, con la evidencia a la vista.</h1>'
        '<p>Ontara convierte los reportes de tu empresa en decisiones priorizadas: a quién cobrar, qué reponer, '
        'qué despachar primero. Cada cifra se puede rastrear hasta su origen.</p></div>'
        '<div class="pilares">' + "".join(f'<div class="pilar"><b>{t}</b><span>{d}</span></div>' for t, d in pilares)
        + "</div></div>", unsafe_allow_html=True)
