# Receita: transcricao em GPU (roda DENTRO do Kaggle, nao no PC).
# Mesmo modelo e mesmos parametros da skill outra-transcrever-audio, pra saida ser comparavel.
# Le todo audio/video do dataset de entrada e grava um .txt por arquivo em /kaggle/working.
import glob, json, os, subprocess, sys, time

T0 = time.time()
# ctranslate2 (motor do faster-whisper) e compilado contra CUDA 12 + cuDNN 9. A imagem do Kaggle
# (dez/2026) nao traz libcublas.so.12, e o erro so aparece na primeira inferencia. Instala as libs
# da NVIDIA por pip e pre-carrega com RTLD_GLOBAL: mudar LD_LIBRARY_PATH com o processo ja
# rodando nao afeta o dlopen.
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "faster-whisper",
                "nvidia-cublas-cu12", "nvidia-cudnn-cu12==9.*"], check=True)
T_INSTALL = time.time() - T0

import ctypes, site
pendentes = [lib for padrao in ("libcublasLt.so.12", "libcublas.so.12", "libcudnn*.so.9")
             for base in site.getsitepackages()
             for lib in sorted(glob.glob(f"{base}/nvidia/*/lib/{padrao}"))]
falhas = []
for _ in range(len(pendentes) + 1):  # varias rodadas: uma lib pode depender de outra da lista
    falhas = []
    for lib in pendentes:
        try:
            ctypes.CDLL(lib, mode=ctypes.RTLD_GLOBAL)
        except OSError:
            falhas.append(lib)
    if not falhas or len(falhas) == len(pendentes):
        break
    pendentes = falhas
print("libs CUDA 12 nao carregadas:", falhas or "nenhuma", flush=True)
subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"])

import numpy as np
from faster_whisper import WhisperModel

EXTS = (".mp3", ".m4a", ".wav", ".ogg", ".opus", ".mp4", ".mov", ".webm", ".mkv", ".aac", ".flac")
IDIOMA = os.environ.get("IDIOMA", "pt")  # trocado pelo runner antes do push
TAXA = 16000


def carregar_pcm(caminho):
    # Decodifica com o ffmpeg do sistema: o decoder interno do faster-whisper quebra no PyAV 15+.
    bruto = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", caminho, "-f", "s16le", "-ac", "1", "-ar", str(TAXA), "-"],
        check=True, capture_output=True).stdout
    return np.frombuffer(bruto, np.int16).astype(np.float32) / 32768.0


def fmt(s):
    h, r = divmod(s, 3600)
    m, s = divmod(r, 60)
    return f"{int(h):02d}:{int(m):02d}:{s:06.3f}"


arquivos = sorted(p for p in glob.glob("/kaggle/input/**/*", recursive=True) if p.lower().endswith(EXTS))
if not arquivos:
    raise SystemExit("nenhum audio/video encontrado em /kaggle/input")

T1 = time.time()
modelo = WhisperModel("large-v3-turbo", device="cuda", compute_type="float16")
T_MODELO = time.time() - T1

relatorio = {"install_seg": round(T_INSTALL, 1), "carregar_modelo_seg": round(T_MODELO, 1), "arquivos": []}
for caminho in arquivos:
    t = time.time()
    pcm = carregar_pcm(caminho)
    segs, _ = modelo.transcribe(
        pcm, language=None if IDIOMA == "auto" else IDIOMA, beam_size=1,
        vad_filter=True, vad_parameters={"min_silence_duration_ms": 500},
        condition_on_previous_text=False)
    nome = os.path.splitext(os.path.basename(caminho))[0]
    with open(f"/kaggle/working/{nome}.txt", "w", encoding="utf-8") as f:
        for s in segs:
            if s.text.strip():
                f.write(f"[{fmt(s.start)}] {s.text.strip()}\n")
    dur = len(pcm) / TAXA
    gasto = time.time() - t
    relatorio["arquivos"].append({"arquivo": os.path.basename(caminho), "audio_seg": round(dur, 1),
                                  "transcricao_seg": round(gasto, 1),
                                  "x_tempo_real": round(dur / gasto, 1) if gasto else None})
    print(f"{nome}: {dur/60:.1f} min de audio em {gasto/60:.1f} min", flush=True)

relatorio["total_seg"] = round(time.time() - T0, 1)
json.dump(relatorio, open("/kaggle/working/tempos.json", "w"), indent=2)
print(json.dumps(relatorio))
