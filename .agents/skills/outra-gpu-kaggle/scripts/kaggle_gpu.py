"""
Roda uma receita de IA em lote na GPU gratuita do Kaggle e traz o resultado de volta.

  python kaggle_gpu.py checar
  python kaggle_gpu.py rodar --receita transcricao --entrada <arquivo|pasta> [...] \
      --saida <pasta> --dados-liberados [--idioma pt] [--timeout-min 120] [--manter-entrada]

Fluxo de `rodar`: sobe a entrada como dataset PRIVADO novo -> espera ficar pronto ->
empurra o kernel da receita (GPU + internet) -> acompanha o status -> baixa a saida ->
apaga o dataset de entrada (a menos que --manter-entrada).

Credenciais: KAGGLE_USERNAME e KAGGLE_API_TOKEN, lidas do ambiente ou de ~/.env.
Sem KAGGLE_API_TOKEN, a CLI usa o login OAuth em cache (`kaggle auth login`).
"""
import argparse, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path

AQUI = Path(__file__).resolve().parent
RECEITAS = AQUI / "receitas"
EXTS = {".mp3", ".m4a", ".wav", ".ogg", ".opus", ".mp4", ".mov", ".webm", ".mkv", ".aac", ".flac",
        ".csv", ".json", ".jsonl", ".txt", ".parquet", ".xlsx"}


def carregar_env():
    env = Path.home() / ".env"
    if env.exists():
        for linha in env.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*(KAGGLE_[A-Z_]+)\s*=\s*(.*)\s*$", linha)
            if m and m.group(1) not in os.environ:
                os.environ[m.group(1)] = m.group(2).strip().strip('"').strip("'")


# A CLI 2.2.5 as vezes devolve rc=0 com erro no texto (ex.: upload que falhou, push recusado).
# Por isso o texto tambem e lido, nao so o codigo de retorno.
SINAIS_DE_ERRO = ("errno", "push error", "too new", "client error", "traceback", "forbidden")


def kaggle(*args, checar=True, cwd=None):
    r = subprocess.run([sys.executable, "-m", "kaggle", *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=cwd)
    saida = (r.stdout or "") + (r.stderr or "")
    rc = r.returncode or (1 if any(s in saida.lower() for s in SINAIS_DE_ERRO) else 0)
    if checar and rc != 0:
        raise SystemExit(f"[kaggle {' '.join(args[:2])}] falhou:\n{saida.strip()[-1500:]}")
    return rc, saida


def usuario():
    u = os.environ.get("KAGGLE_USERNAME", "").strip()
    if not u:
        raise SystemExit("KAGGLE_USERNAME nao definido (coloque no ~/.env).")
    return u


def cmd_checar(_):
    u = usuario()
    rc, out = kaggle("kernels", "list", "--mine", "--page-size", "1", checar=False)
    if rc != 0:
        raise SystemExit("Autenticacao falhou. Rode `python -m kaggle auth login` ou defina "
                         "KAGGLE_API_TOKEN no ~/.env.\n" + out.strip())
    print(f"ok: autenticado como {u}")


def juntar_entrada(entradas, destino):
    n = 0
    for e in map(Path, entradas):
        itens = [e] if e.is_file() else [p for p in e.rglob("*") if p.is_file()]
        for p in itens:
            if p.suffix.lower() in EXTS:
                shutil.copy2(p, destino / p.name)
                n += 1
    if not n:
        raise SystemExit("nenhum arquivo suportado na entrada.")
    return n


def ultima_linha(out):
    linhas = [l.strip() for l in out.strip().splitlines() if l.strip()]
    return linhas[-1] if linhas else ""


def status_dataset(out):
    # Resposta boa e uma palavra so ("ready"). Nao usar "in": o texto de erro contem "already".
    s = ultima_linha(out).lower()
    return "ok" if s == "ready" else "falha" if s in ("error", "failed") else "espera"


def status_kernel(out):
    m = re.search(r'status\s+"?(?:KernelWorkerStatus\.)?([A-Za-z_]+)', out)
    if not m:
        # Logo apos o push a API ainda responde 404: tratar como "ainda nao existe".
        return "espera"
    s = m.group(1).upper()
    return "ok" if s == "COMPLETE" else "falha" if s in ("ERROR", "CANCEL_REQUESTED", "CANCEL_ACKNOWLEDGED") else "espera"


def esperar(pergunta, classificar, timeout_s, intervalo=20):
    inicio = time.time()
    while time.time() - inicio < timeout_s:
        _, out = pergunta()
        estado = classificar(out)
        if estado != "espera":
            return estado == "ok", out
        print(f"  ...{int(time.time() - inicio)}s: {ultima_linha(out)[:120] or '?'}", flush=True)
        time.sleep(intervalo)
    return False, "timeout"


def cmd_rodar(a):
    if not a.dados_liberados:
        raise SystemExit("Recusado: passe --dados-liberados so depois de confirmar que a entrada e "
                         "material publico/proprio ou que o usuario decidiu enviar este dado ao Kaggle.")
    receita = RECEITAS / f"{a.receita}.py"
    if not receita.exists():
        raise SystemExit(f"receita inexistente: {a.receita} (ha: {[p.stem for p in RECEITAS.glob('*.py')]})")
    u = usuario()
    carimbo = time.strftime("%Y%m%d-%H%M%S")
    ds_slug = f"gpu-kaggle-entrada-{carimbo}"
    ds_id = f"{u}/{ds_slug}"
    k_slug = f"gpu-kaggle-{a.receita}"
    k_id = f"{u}/{k_slug}"
    saida = Path(a.saida).resolve()
    saida.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    # A CLI 2.2.5 no Windows quebra com caminho absoluto no upload (monta um arquivo de cache
    # invalido e devolve rc=0). Por isso todo comando que le pasta roda com cwd nela e "-p .".
    subiu = False
    try:
        with tempfile.TemporaryDirectory() as tmp:
            ds_dir, k_dir = Path(tmp, "ds"), Path(tmp, "k")
            ds_dir.mkdir(); k_dir.mkdir()

            n = juntar_entrada(a.entrada, ds_dir)
            (ds_dir / "dataset-metadata.json").write_text(json.dumps(
                {"title": ds_slug, "id": ds_id, "licenses": [{"name": "CC0-1.0"}]}), encoding="utf-8")
            print(f"[1/5] subindo {n} arquivo(s) como dataset privado {ds_id}", flush=True)
            subiu = True  # a partir daqui pode haver algo no Kaggle pra apagar
            _, out = kaggle("datasets", "create", "-p", ".", cwd=ds_dir)  # sem -u: privado
            if "upload successful" not in out.lower():
                raise SystemExit(f"upload nao confirmado:\n{out.strip()[-800:]}")

            print("[2/5] esperando o dataset ficar pronto", flush=True)
            ok, out = esperar(lambda: kaggle("datasets", "status", ds_id, checar=False),
                              status_dataset, 15 * 60, intervalo=10)
            if not ok:
                raise SystemExit(f"dataset nao ficou pronto: {ultima_linha(out)}")

            codigo = receita.read_text(encoding="utf-8").replace(
                'IDIOMA = os.environ.get("IDIOMA", "pt")', f'IDIOMA = "{a.idioma}"')
            (k_dir / "receita.py").write_text(codigo, encoding="utf-8")
            (k_dir / "kernel-metadata.json").write_text(json.dumps({
                "id": k_id, "title": k_slug, "code_file": "receita.py", "language": "python",
                "kernel_type": "script", "is_private": True, "enable_gpu": True, "enable_internet": True,
                "dataset_sources": [ds_id], "competition_sources": [], "kernel_sources": []}),
                encoding="utf-8")
            print(f"[3/5] enviando a receita '{a.receita}' pra GPU ({k_id})", flush=True)
            kaggle("kernels", "push", "-p", ".", cwd=k_dir)

        print("[4/5] rodando (a maquina leva alguns minutos pra ligar)", flush=True)
        ok, out = esperar(lambda: kaggle("kernels", "status", k_id, checar=False),
                          status_kernel, a.timeout_min * 60, intervalo=30)

        print("[5/5] baixando saida e log", flush=True)
        kaggle("kernels", "output", k_id, "-p", ".", cwd=saida, checar=False)
    finally:
        if subiu and not a.manter_entrada:
            rc, msg = kaggle("datasets", "delete", ds_id, "-y", checar=False)
            if rc != 0 and "not found" not in msg.lower():
                print(f"AVISO: nao consegui apagar o dataset {ds_id}; apague em kaggle.com/datasets.\n"
                      f"{msg.strip()[-500:]}")

    if not ok:
        raise SystemExit(f"kernel nao terminou bem ({out.strip()}). Log baixado em {saida}.")
    tempos = saida / "tempos.json"
    print(f"\nconcluido em {(time.time() - t0) / 60:.1f} min de ponta a ponta. Saida: {saida}")
    if tempos.exists():
        print(tempos.read_text(encoding="utf-8"))


def main():
    carregar_env()
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("checar").set_defaults(f=cmd_checar)
    r = sub.add_parser("rodar")
    r.add_argument("--receita", required=True)
    r.add_argument("--entrada", nargs="+", required=True)
    r.add_argument("--saida", required=True)
    r.add_argument("--idioma", default="pt")
    r.add_argument("--timeout-min", type=int, default=120)
    r.add_argument("--manter-entrada", action="store_true")
    r.add_argument("--dados-liberados", action="store_true")
    r.set_defaults(f=cmd_rodar)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
