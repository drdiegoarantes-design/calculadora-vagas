"""
preparar_dados_tse.py
Baixa os dados eleitorais do TSE (2024) e cria os JSONs usados pela calculadora.
Execute UMA VEZ antes de usar a integração automática do site.

Uso:  python preparar_dados_tse.py
"""

import urllib.request
import zipfile
import io
import csv
import json
import os
import sys

CDN = "https://cdn.tse.jus.br/estatistica/sead/odsele"
PARTIDO_URL   = f"{CDN}/votacao_partido_munzona/votacao_partido_munzona_2024.zip"
CANDIDATO_URL = f"{CDN}/votacao_candidato_munzona/votacao_candidato_munzona_2024.zip"
CONSULTA_URL  = f"{CDN}/consulta_cand/consulta_cand_2024.zip"
OUTPUT_DIR    = "dados_tse"

os.makedirs(OUTPUT_DIR, exist_ok=True)

# ─────────────────────────────────────────────────────────
def baixar(url, dest, desc):
    if os.path.exists(dest):
        print(f"  [{desc}] já baixado ({round(os.path.getsize(dest)/1e6,1)} MB) — pulando")
        return
    print(f"  [{desc}] baixando de {url} ...")
    def progresso(bloco, tamanho_bloco, total):
        if total > 0:
            pct = min(bloco * tamanho_bloco / total * 100, 100)
            print(f"\r    {pct:.0f}%  ({round(pct*total/100/1e6,1)} / {round(total/1e6,1)} MB)", end="", flush=True)
    urllib.request.urlretrieve(url, dest, reporthook=progresso)
    print(f"\r    Concluído: {round(os.path.getsize(dest)/1e6,1)} MB")

# ─────────────────────────────────────────────────────────
def normalizar_partido(row):
    """Retorna (sigla_chave, nome_exibicao) priorizando federação."""
    nm_fed  = row.get("NM_FEDERACAO", "")
    sg_fed  = row.get("SG_FEDERACAO", "")
    ds_comp = row.get("DS_COMPOSICAO_FEDERACAO", "") or row.get("DS_COMPOSICAO_COLIGACAO", "")
    sg_part = row.get("SG_PARTIDO", "")
    nm_part = row.get("NM_PARTIDO", sg_part)

    if nm_fed and nm_fed not in ("#NULO#", ""):
        sigla = sg_fed if (sg_fed and sg_fed != "#NULO#") else sg_part
        nome  = nm_fed
    else:
        sigla = sg_part
        nome  = nm_part
    return sigla, nome

# ─────────────────────────────────────────────────────────
def processar_partidos(zip_path):
    print("\n[2/5] Processando partidos por município ...")
    from collections import defaultdict

    uf_data = defaultdict(lambda: defaultdict(dict))  # uf -> mun -> sigla -> {nome, votos}

    with zipfile.ZipFile(zip_path) as z:
        arquivos = [f for f in z.namelist() if f.endswith(".csv")]
        for i, fname in enumerate(arquivos, 1):
            uf = fname.split("_")[-1].replace(".csv", "")
            print(f"  ({i}/{len(arquivos)}) {fname} ...", end=" ", flush=True)
            with z.open(fname) as f:
                reader = csv.DictReader(io.TextIOWrapper(f, encoding="latin-1"), delimiter=";")
                count = 0
                for row in reader:
                    if row.get("CD_CARGO") != "13":   # só Vereador
                        continue
                    mun   = row.get("NM_MUNICIPIO", "")
                    votos = int(row.get("QT_VOTOS_NOMINAIS_VALIDOS", "0") or 0)
                    sigla, nome = normalizar_partido(row)

                    if sigla not in uf_data[uf][mun]:
                        uf_data[uf][mun][sigla] = {"nome": nome, "votos": 0, "sigla_partido": row.get("SG_PARTIDO","")}
                    uf_data[uf][mun][sigla]["votos"] += votos
                    count += 1
            print(f"OK ({count} linhas)")

    # Salvar um JSON por UF
    municipios_index = {}
    for uf, muns in uf_data.items():
        out = {}
        for mun, parts in muns.items():
            lista = [
                {"sigla": s, "nome": v["nome"], "sigla_partido": v["sigla_partido"], "votos": v["votos"]}
                for s, v in sorted(parts.items(), key=lambda x: -x[1]["votos"])
                if v["votos"] > 0
            ]
            if lista:
                out[mun] = lista
        path = os.path.join(OUTPUT_DIR, f"PARTIDOS_{uf}.json")
        with open(path, "w", encoding="utf-8") as fout:
            json.dump(out, fout, ensure_ascii=False, separators=(",", ":"))
        municipios_index[uf] = sorted(out.keys())
        print(f"  Salvo: {path}  ({len(out)} municípios)")

    # Índice geral de municípios
    idx_path = os.path.join(OUTPUT_DIR, "MUNICIPIOS.json")
    with open(idx_path, "w", encoding="utf-8") as fout:
        json.dump(municipios_index, fout, ensure_ascii=False, separators=(",", ":"))
    total = sum(len(v) for v in municipios_index.values())
    print(f"\n  Índice salvo: {idx_path}  ({total} municípios em {len(municipios_index)} estados)")

# ─────────────────────────────────────────────────────────
def carregar_generos(zip_consulta, cargo="13"):
    """Retorna dict {SQ_CANDIDATO: 'F'|'M'} a partir do consulta_cand."""
    print("\n  Carregando gêneros do consulta_cand ...", end=" ", flush=True)
    generos = {}
    with zipfile.ZipFile(zip_consulta) as z:
        arquivos = [f for f in z.namelist() if f.endswith(".csv") and "BRASIL" not in f]
        for fname in arquivos:
            with z.open(fname) as f:
                reader = csv.DictReader(io.TextIOWrapper(f, encoding="latin-1"), delimiter=";")
                for row in reader:
                    if row.get("CD_CARGO") != cargo:
                        continue
                    sq = row.get("SQ_CANDIDATO", "")
                    ds = row.get("DS_GENERO", "").upper()
                    if sq and ds:
                        generos[sq] = "F" if "FEM" in ds else "M"
    print(f"OK ({len(generos)} candidatos)")
    return generos

# ─────────────────────────────────────────────────────────
def processar_candidatos(zip_path, generos=None):
    print("\n[4/5] Processando candidatos por município ...")
    from collections import defaultdict

    generos = generos or {}
    uf_data = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))

    with zipfile.ZipFile(zip_path) as z:
        arquivos = [f for f in z.namelist() if f.endswith(".csv")]
        for i, fname in enumerate(arquivos, 1):
            uf = fname.split("_")[-1].replace(".csv", "")
            print(f"  ({i}/{len(arquivos)}) {fname} ...", end=" ", flush=True)
            with z.open(fname) as f:
                reader = csv.DictReader(io.TextIOWrapper(f, encoding="latin-1"), delimiter=";")
                count = 0
                seen = defaultdict(int)
                for row in reader:
                    if row.get("CD_CARGO") != "13":
                        continue
                    mun   = row.get("NM_MUNICIPIO", "")
                    nome  = row.get("NM_URNA_CANDIDATO", "") or row.get("NM_CANDIDATO", "")
                    votos = int(row.get("QT_VOTOS_NOMINAIS_VALIDOS", "0") or 0)
                    sq    = row.get("SQ_CANDIDATO", "")
                    sigla, _ = normalizar_partido(row)

                    key = (mun, sigla, nome)
                    if key in seen:
                        uf_data[uf][mun][sigla][seen[key]]["votos"] += votos
                    else:
                        idx = len(uf_data[uf][mun][sigla])
                        cand = {"nome": nome, "votos": votos}
                        g = generos.get(sq, "")
                        if g:
                            cand["genero"] = g
                        sg_part = row.get("SG_PARTIDO", "").strip()
                        if sg_part and sg_part not in ("#NULO#", "#NULO", "") and sg_part != sigla:
                            cand["partido"] = sg_part
                        uf_data[uf][mun][sigla].append(cand)
                        seen[key] = idx
                    count += 1
            print(f"OK ({count} linhas)")

    for uf, muns in uf_data.items():
        out = {}
        for mun, parties in muns.items():
            out[mun] = {
                sigla: sorted(cands, key=lambda x: -x["votos"])
                for sigla, cands in parties.items()
            }
        path = os.path.join(OUTPUT_DIR, f"CANDIDATOS_{uf}.json")
        with open(path, "w", encoding="utf-8") as fout:
            json.dump(out, fout, ensure_ascii=False, separators=(",", ":"))
        print(f"  Salvo: {path}")

def processar_vagas(zip_path):
    print("\n[5/5] Extraindo número de vagas por município ...")
    from collections import defaultdict

    vagas_total = {}

    with zipfile.ZipFile(zip_path) as z:
        arquivos = [f for f in z.namelist() if f.endswith(".csv") and "BRASIL" not in f]
        for i, fname in enumerate(arquivos, 1):
            uf = fname.split("_")[-1].replace(".csv", "")
            print(f"  ({i}/{len(arquivos)}) {fname} ...", end=" ", flush=True)
            with z.open(fname) as f:
                reader = csv.DictReader(io.TextIOWrapper(f, encoding="latin-1"), delimiter=";")
                muns = defaultdict(lambda: defaultdict(set))
                for row in reader:
                    if row.get("CD_CARGO") != "13":
                        continue
                    mun = row.get("NM_MUNICIPIO", "")
                    sit = row.get("DS_SIT_TOT_TURNO", "")
                    sq  = row.get("SQ_CANDIDATO", "")
                    muns[mun][sit].add(sq)

            vagas_uf = {}
            for mun, sits in muns.items():
                eleitos = sits.get("ELEITO POR QP", set()) | sits.get("ELEITO POR MÉDIA", set())
                if eleitos:
                    vagas_uf[mun] = len(eleitos)
            vagas_total[uf] = vagas_uf
            print(f"OK ({len(vagas_uf)} municípios)")

    path = os.path.join(OUTPUT_DIR, "VAGAS.json")
    with open(path, "w", encoding="utf-8") as fout:
        json.dump(vagas_total, fout, ensure_ascii=False, separators=(",", ":"))
    total = sum(len(v) for v in vagas_total.values())
    print(f"  Salvo: {path}  ({total} municípios)")

# ─────────────────────────────────────────────────────────
def main():
    print("=" * 60)
    print("  PREPARAÇÃO DE DADOS DO TSE — Eleições 2024")
    print("=" * 60)

    zip_part    = os.path.join(OUTPUT_DIR, "partido_2024.zip")
    zip_cand    = os.path.join(OUTPUT_DIR, "candidato_2024.zip")
    zip_consulta = os.path.join(OUTPUT_DIR, "consulta_cand_2024.zip")

    print("\n[1/5] Baixando dados de partidos ...")
    baixar(PARTIDO_URL, zip_part, "Partidos")

    processar_partidos(zip_part)

    print("\n[3/5] Baixando dados de candidatos (arquivo grande ~100 MB) ...")
    baixar(CANDIDATO_URL, zip_cand, "Candidatos")

    print("\n[3b] Baixando consulta_cand (gênero dos candidatos) ...")
    baixar(CONSULTA_URL, zip_consulta, "ConsultaCand")
    generos = carregar_generos(zip_consulta, cargo="13")

    processar_candidatos(zip_cand, generos=generos)

    processar_vagas(zip_cand)

    print("\n" + "=" * 60)
    print("  CONCLUÍDO!")
    print(f"  Dados salvos em: {os.path.abspath(OUTPUT_DIR)}")
    print("  Abra a calculadora no navegador e use o botão 'Buscar no TSE'")
    print("=" * 60)

if __name__ == "__main__":
    main()
