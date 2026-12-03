"""
preparar_dados_tse_2026.py
Baixa os dados das Eleições Gerais 2026 do TSE e cria os JSONs para a aba
"Deputados 2026 – PA" da calculadora.

Cargos extraídos (somente Pará):
  CD_CARGO 6 = Deputado Estadual  →  chave "DEP_ESTADUAL"
  CD_CARGO 7 = Deputado Federal   →  chave "DEP_FEDERAL"

Saída (em dados_tse/):
  PARTIDOS_PA_2026.json   — {cargo: [{sigla, nome, votos, votos_leg}]}
  CANDIDATOS_PA_2026.json — {cargo: {sigla: [{nome, votos}]}}

Execute UMA VEZ:  python preparar_dados_tse_2026.py
"""

import urllib.request, zipfile, io, csv, json, os, sys
from collections import defaultdict

CDN = "https://cdn.tse.jus.br/estatistica/sead/odsele"
PARTIDO_URL   = f"{CDN}/votacao_partido_munzona/votacao_partido_munzona_2026.zip"
CANDIDATO_URL = f"{CDN}/votacao_candidato_munzona/votacao_candidato_munzona_2026.zip"
CONSULTA_URL  = f"{CDN}/consulta_cand/consulta_cand_2026.zip"
OUTPUT_DIR    = "dados_tse"
UF_ALVO       = "PA"

# Mapeamento CD_CARGO → chave JSON
# TSE: CD_CARGO 6 = Deputado Federal, 7 = Deputado Estadual
CARGOS = {"6": "DEP_FEDERAL", "7": "DEP_ESTADUAL"}

os.makedirs(OUTPUT_DIR, exist_ok=True)

def baixar(url, dest, desc):
    if os.path.exists(dest):
        print(f"  [{desc}] já baixado ({round(os.path.getsize(dest)/1e6,1)} MB) — pulando")
        return
    print(f"  [{desc}] baixando de {url} ...")
    def prog(b, bs, total):
        if total > 0:
            pct = min(b*bs/total*100, 100)
            print(f"\r    {pct:.0f}%  ({round(pct*total/100/1e6,1)}/{round(total/1e6,1)} MB)", end="", flush=True)
    urllib.request.urlretrieve(url, dest, reporthook=prog)
    print(f"\r    Concluído: {round(os.path.getsize(dest)/1e6,1)} MB")

NULOS = {"#NULO#", "#NULO", "", "-1"}

def normalizar_partido(row):
    nm_fed  = row.get("NM_FEDERACAO","").strip()
    sg_fed  = row.get("SG_FEDERACAO","").strip()
    sg_part = row.get("SG_PARTIDO","").strip()
    nm_part = row.get("NM_PARTIDO", sg_part).strip()
    if nm_fed and nm_fed not in NULOS:
        sigla = sg_fed if (sg_fed and sg_fed not in NULOS) else sg_part
        return sigla, nm_fed
    return sg_part, nm_part

# ─────────────────────────────────────────────────────────
def processar_partidos(zip_path):
    print("\n[2/4] Processando partidos — PA 2026 ...")
    # cargo -> sigla -> {nome, votos, votos_leg}
    data = {c: {} for c in CARGOS.values()}

    with zipfile.ZipFile(zip_path) as z:
        # Prefere o arquivo específico do PA; só cai no BRASIL se não existir
        pa_file = next((f for f in z.namelist() if f.endswith(f"_{UF_ALVO}.csv")), None)
        if not pa_file:
            pa_file = next((f for f in z.namelist() if f.endswith("_BRASIL.csv")), None)
        if not pa_file:
            raise FileNotFoundError("Arquivo PA não encontrado no ZIP")

        print(f"  Lendo {pa_file} ...", end=" ", flush=True)
        count = 0
        with z.open(pa_file) as f:
            reader = csv.DictReader(io.TextIOWrapper(f, encoding="latin-1"), delimiter=";")
            for row in reader:
                if row.get("SG_UF","") != UF_ALVO:
                    continue
                cd = row.get("CD_CARGO","")
                if cd not in CARGOS:
                    continue
                cargo_key = CARGOS[cd]
                sigla, nome = normalizar_partido(row)
                votos_nom = int(row.get("QT_VOTOS_NOMINAIS_VALIDOS","0") or 0)
                votos_leg = int(row.get("QT_TOTAL_VOTOS_LEG_VALIDOS","0") or 0)
                if sigla not in data[cargo_key]:
                    data[cargo_key][sigla] = {"nome": nome, "votos": 0, "votos_leg": 0,
                                               "sigla_partido": row.get("SG_PARTIDO","")}
                data[cargo_key][sigla]["votos"]     += votos_nom
                data[cargo_key][sigla]["votos_leg"] += votos_leg
                count += 1
        print(f"OK ({count} linhas PA)")

    out = {}
    for cargo_key, partidos in data.items():
        lista = [
            {"sigla": s, "nome": v["nome"], "sigla_partido": v["sigla_partido"],
             "votos": v["votos"] + v["votos_leg"], "votos_leg": v["votos_leg"]}
            for s, v in sorted(partidos.items(), key=lambda x: -(x[1]["votos"]+x[1]["votos_leg"]))
            if v["votos"] + v["votos_leg"] > 0
        ]
        out[cargo_key] = lista
        print(f"  {cargo_key}: {len(lista)} partidos")

    path = os.path.join(OUTPUT_DIR, "PARTIDOS_PA_2026.json")
    with open(path, "w", encoding="utf-8") as fout:
        json.dump(out, fout, ensure_ascii=False, separators=(",",":"))
    print(f"  Salvo: {path}")

# ─────────────────────────────────────────────────────────
def carregar_generos(zip_consulta):
    """Retorna dict {SQ_CANDIDATO: 'F'|'M'} para cargos 6 e 7 (dep. federal e estadual)."""
    print("\n  Carregando gêneros do consulta_cand 2026 ...", end=" ", flush=True)
    generos = {}
    cargos_alvo = set(CARGOS.keys())
    with zipfile.ZipFile(zip_consulta) as z:
        # consulta_cand vem em arquivos por UF, evita BRASIL para não duplicar
        arquivos = [f for f in z.namelist() if f.endswith(".csv") and "BRASIL" not in f]
        for fname in arquivos:
            with z.open(fname) as f:
                reader = csv.DictReader(io.TextIOWrapper(f, encoding="latin-1"), delimiter=";")
                for row in reader:
                    if row.get("SG_UF","") != UF_ALVO:
                        continue
                    if row.get("CD_CARGO","") not in cargos_alvo:
                        continue
                    sq = row.get("SQ_CANDIDATO","")
                    ds = row.get("DS_GENERO","").upper()
                    if sq and ds:
                        generos[sq] = "F" if "FEM" in ds else "M"
    print(f"OK ({len(generos)} candidatos)")
    return generos

# ─────────────────────────────────────────────────────────
def processar_candidatos(zip_path, generos=None):
    print("\n[4/5] Processando candidatos — PA 2026 ...")
    generos = generos or {}
    # cargo -> sigla -> [{nome, votos, genero?}]
    data = {c: defaultdict(list) for c in CARGOS.values()}
    seen = {c: {} for c in CARGOS.values()}   # (sigla, nome_urna) -> index

    with zipfile.ZipFile(zip_path) as z:
        pa_file = next((f for f in z.namelist() if f.endswith(f"_{UF_ALVO}.csv")), None)
        if not pa_file:
            pa_file = next((f for f in z.namelist() if f.endswith("_BRASIL.csv")), None)
        if not pa_file:
            raise FileNotFoundError("Arquivo PA não encontrado no ZIP")

        print(f"  Lendo {pa_file} ...", end=" ", flush=True)
        count = 0
        with z.open(pa_file) as f:
            reader = csv.DictReader(io.TextIOWrapper(f, encoding="latin-1"), delimiter=";")
            for row in reader:
                if row.get("SG_UF","") != UF_ALVO:
                    continue
                cd = row.get("CD_CARGO","")
                if cd not in CARGOS:
                    continue
                cargo_key = CARGOS[cd]
                sigla, _ = normalizar_partido(row)
                sg_part  = row.get("SG_PARTIDO","").strip()
                nome  = row.get("NM_URNA_CANDIDATO","") or row.get("NM_CANDIDATO","")
                votos = int(row.get("QT_VOTOS_NOMINAIS_VALIDOS","0") or 0)
                sq    = row.get("SQ_CANDIDATO","")
                key = (sigla, nome)
                if key in seen[cargo_key]:
                    data[cargo_key][sigla][seen[cargo_key][key]]["votos"] += votos
                else:
                    idx = len(data[cargo_key][sigla])
                    cand = {"nome": nome, "votos": votos}
                    g = generos.get(sq, "")
                    if g:
                        cand["genero"] = g
                    # Armazena partido individual quando candidato está em federação
                    if sg_part and sg_part not in NULOS and sg_part != sigla:
                        cand["partido"] = sg_part
                    data[cargo_key][sigla].append(cand)
                    seen[cargo_key][key] = idx
                count += 1
        print(f"OK ({count} linhas PA)")

    out = {}
    for cargo_key, partidos in data.items():
        out[cargo_key] = {
            sigla: sorted(cands, key=lambda x: -x["votos"])
            for sigla, cands in partidos.items()
        }
        total_cands = sum(len(v) for v in out[cargo_key].values())
        print(f"  {cargo_key}: {total_cands} candidatos")

    path = os.path.join(OUTPUT_DIR, "CANDIDATOS_PA_2026.json")
    with open(path, "w", encoding="utf-8") as fout:
        json.dump(out, fout, ensure_ascii=False, separators=(",",":"))
    print(f"  Salvo: {path}")

# ─────────────────────────────────────────────────────────
def main():
    print("=" * 60)
    print("  TSE 2026 — Deputados do Pará")
    print("=" * 60)

    zip_part     = os.path.join(OUTPUT_DIR, "partido_2026.zip")
    zip_cand     = os.path.join(OUTPUT_DIR, "candidato_2026.zip")
    zip_consulta = os.path.join(OUTPUT_DIR, "consulta_cand_2026.zip")

    print("\n[1/5] Baixando dados de partidos 2026 ...")
    baixar(PARTIDO_URL, zip_part, "Partidos 2026")

    processar_partidos(zip_part)

    print("\n[3/5] Baixando dados de candidatos 2026 (arquivo grande ~100 MB) ...")
    baixar(CANDIDATO_URL, zip_cand, "Candidatos 2026")

    print("\n[4/5] Baixando consulta_cand 2026 (gênero dos candidatos) ...")
    baixar(CONSULTA_URL, zip_consulta, "ConsultaCand 2026")
    generos = carregar_generos(zip_consulta)

    processar_candidatos(zip_cand, generos=generos)

    print("\n" + "=" * 60)
    print("  CONCLUÍDO! [5/5]")
    print(f"  Salvo em: {os.path.abspath(OUTPUT_DIR)}")
    print("  Abra a calculadora e clique na aba 'Deputados 2026 — PA'")
    print("=" * 60)

if __name__ == "__main__":
    main()
