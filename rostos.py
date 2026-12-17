#!/usr/bin/env python3
"""
Motor de rostos da Fototeca — 100% local, nada sai do PC.

Modelos (OpenCV Zoo, licença limpa para distribuir):
- YuNet  (detecção + 5 pontos do rosto) — MIT, Shiqi Yu
- SFace  (embedding de 128 números por rosto) — Apache-2.0
Os textos das licenças vão em licencas/. Os modelos ficam em modelos/
e viajam dentro do instalador.

Índice incremental em dados/rostos.json: arquivo já processado (mesmo
tamanho e data) não é reprocessado; pausar e retomar não perde nada.
Agrupamento por pessoa: cada rosto entra no grupo mais parecido acima
do limiar; fases da mesma pessoa podem virar grupos separados e a
usuária junta na tela (o programa lembra para sempre).
"""
import hashlib
import json
import threading
import time
import uuid
from pathlib import Path

# Limiar de cosseno do SFace: a recomendação do OpenCV é 0,363 para
# "mesma pessoa" (face x face). Para AGRUPAR, comparar face com o
# centroide cru do grupo não funciona em biblioteca grande: o centroide
# vira uma "cara média" parecida com todo mundo (medido na biblioteca
# real da Su, 17/12/2026: 76.819 rostos viraram 4.154 grupos, com
# centroides de grupos diferentes a 0,83+ de semelhança).
# Agrupamento v2 (reagrupar): embeddings centrados na média global e
# renormalizados, greedy por qualidade com limiar 0,25 e trava
# cannot-link (dois rostos da MESMA foto nunca caem no mesmo grupo —
# são pessoas diferentes), depois fusão de centroides a 0,35 também
# com cannot-link. No índice real: 4.154 -> 427 grupos, maior grupo
# estável, zero colisão de mesma foto (antes 2,64% dos pares).
LIMIAR_AGRUPAR = 0.25
LIMIAR_FUNDIR = 0.35
LIMIAR_ACHAR = 0.363
VERSAO_AGRUPAMENTO = 2


class MotorRostos:
    def __init__(self, pasta_modelos: Path, pasta_dados: Path):
        self.modelos = Path(pasta_modelos)
        self.arquivo = Path(pasta_dados) / "rostos.json"
        self._det = None
        self._rec = None
        self._trava = threading.RLock()
        self.estado = {"rodando": False, "pausado": False, "total": 0,
                       "feitos": 0, "rostos": 0, "erro": None, "etapa": ""}
        self.dados = self._carregar()

    # ---------- persistência ----------
    def _carregar(self):
        if self.arquivo.is_file():
            try:
                d = json.loads(self.arquivo.read_text(encoding="utf-8"))
                d.setdefault("arquivos", {})
                d.setdefault("pessoas", [])
                return d
            except Exception:
                pass
        return {"arquivos": {}, "pessoas": []}

    def salvar(self):
        # trava + temporário único: a thread de varredura e as ações da
        # tela podem salvar ao mesmo tempo sem disputar o mesmo arquivo
        with self._trava:
            self.arquivo.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.arquivo.with_suffix(f".{uuid.uuid4().hex}.tmp")
            tmp.write_text(json.dumps(self.dados, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.arquivo)

    # ---------- modelos ----------
    def disponivel(self):
        try:
            import cv2  # noqa
        except Exception:
            return False
        return (self.modelos / "face_detection_yunet_2023mar.onnx").is_file() and \
               (self.modelos / "face_recognition_sface_2021dec.onnx").is_file()

    def _modelos(self):
        if self._det is None:
            import cv2
            self._det = cv2.FaceDetectorYN.create(
                str(self.modelos / "face_detection_yunet_2023mar.onnx"),
                "", (320, 320), 0.6, 0.3, 5000)
            self._rec = cv2.FaceRecognizerSF.create(
                str(self.modelos / "face_recognition_sface_2021dec.onnx"), "")
        return self._det, self._rec

    def _imagem(self, caminho: Path):
        """Lê foto (com orientação EXIF) ou um quadro do vídeo, em BGR."""
        import cv2
        import numpy as np
        if caminho.suffix.lower() in {".mp4", ".mov", ".mkv", ".avi", ".wmv", ".3gp", ".m4v"}:
            cap = cv2.VideoCapture(str(caminho))
            total = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
            if total > 10:
                cap.set(cv2.CAP_PROP_POS_FRAMES, total // 2)
            ok, quadro = cap.read()
            cap.release()
            return quadro if ok else None
        try:
            from PIL import Image, ImageOps
            try:
                import pillow_heif
                pillow_heif.register_heif_opener()
            except Exception:
                pass
            with Image.open(caminho) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                return cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)
        except Exception:
            return cv2.imread(str(caminho))

    def detectar(self, img):
        """Devolve [{caixa:[x,y,w,h], nota, emb:[128]}] de uma imagem BGR."""
        import cv2
        import numpy as np
        if img is None:
            return []
        det, rec = self._modelos()
        h, w = img.shape[:2]
        escala = 1.0
        trabalho = img
        if max(w, h) > 1600:  # acelera sem perder rostinho de grupo
            escala = 1600 / max(w, h)
            trabalho = cv2.resize(img, (int(w * escala), int(h * escala)))
        th, tw = trabalho.shape[:2]
        det.setInputSize((tw, th))
        _, rostos = det.detect(trabalho)
        saida = []
        if rostos is None:
            return saida
        for r in rostos:
            x, y, rw, rh = (float(v) / escala for v in r[:4])
            if rw < 24 or rh < 24:  # ruído minúsculo
                continue
            alinhado = rec.alignCrop(trabalho, r)
            emb = rec.feature(alinhado).flatten().astype(float)
            norma = float(np.linalg.norm(emb)) or 1.0
            emb = (emb / norma).tolist()
            saida.append({"caixa": [round(x), round(y), round(rw), round(rh)],
                          "nota": round(float(r[14]), 3), "emb": [round(v, 5) for v in emb]})
        return saida

    def detectar_bytes(self, conteudo: bytes):
        import cv2
        import numpy as np
        img = cv2.imdecode(np.frombuffer(conteudo, np.uint8), cv2.IMREAD_COLOR)
        if img is None:  # HEIC e afins via Pillow
            import io
            from PIL import Image, ImageOps
            try:
                import pillow_heif
                pillow_heif.register_heif_opener()
            except Exception:
                pass
            with Image.open(io.BytesIO(conteudo)) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                img = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)
        return self.detectar(img)

    # ---------- agrupamento ----------
    @staticmethod
    def _centroide(embs):
        import numpy as np
        c = np.mean(np.array(embs, dtype=float), axis=0)
        n = float(np.linalg.norm(c)) or 1.0
        return (c / n).tolist()

    @staticmethod
    def _cosseno(a, b):
        return float(sum(x * y for x, y in zip(a, b)))

    def _faces(self):
        """Todas as faces indexadas: {id, caminho, caixa, nota, emb}."""
        for caminho, reg in self.dados["arquivos"].items():
            for i, f in enumerate(reg.get("faces", [])):
                yield {"id": f"{hashlib.sha1(caminho.encode()).hexdigest()[:12]}:{i}",
                       "caminho": caminho, **f}

    def _centrado(self, emb):
        """Embedding no espaço centrado (média global removida)."""
        import numpy as np
        v = np.array(emb, dtype=float)
        media = self.dados.get("media_global")
        if media:
            v = v - np.array(media, dtype=float)
        n = float(np.linalg.norm(v)) or 1.0
        return v / n

    def _atribuir(self, face):
        """Coloca a face no grupo mais parecido ou cria grupo novo.

        Com média global conhecida (depois do primeiro reagrupar),
        compara no espaço centrado. O cannot-link da mesma foto e a
        fusão fina acontecem no reagrupar() ao fim da varredura.
        """
        import numpy as np
        v = self._centrado(face["emb"])
        melhor, melhor_nota = None, LIMIAR_AGRUPAR
        for p in self.dados["pessoas"]:
            if p.get("tipo") == "ignorado":
                continue
            centro = p.get("centroide_centrado") or p["centroide"]
            nota = float(np.dot(v, np.array(centro, dtype=float)))
            if nota > melhor_nota:
                melhor, melhor_nota = p, nota
        if melhor is None:
            melhor = {"id": uuid.uuid4().hex[:12], "nome": "", "nascimento": "",
                      "tipo": "pessoa", "faces": [], "centroide": face["emb"],
                      "centroide_centrado": [round(float(x), 5) for x in v]}
            self.dados["pessoas"].append(melhor)
        if face["id"] not in melhor["faces"]:
            melhor["faces"].append(face["id"])
        return melhor

    def _recalcular_centroides(self):
        por_id = {f["id"]: f for f in self._faces()}
        for p in self.dados["pessoas"]:
            embs = [por_id[i]["emb"] for i in p["faces"] if i in por_id]
            p["faces"] = [i for i in p["faces"] if i in por_id]
            if embs:
                p["centroide"] = self._centroide(embs)
                import numpy as np
                v = np.mean([self._centrado(e) for e in embs], axis=0)
                v = v / (float(np.linalg.norm(v)) or 1.0)
                p["centroide_centrado"] = [round(float(x), 5) for x in v]
        self.dados["pessoas"] = [p for p in self.dados["pessoas"] if p["faces"]]


    # ---------- reagrupamento v2 (a partir dos embeddings salvos) ----------
    def reagrupar(self):
        """Reagrupa todas as faces já indexadas, sem reler foto nenhuma.

        Preserva nome/nascimento/tipo (pet/ignorado) pelo grupo antigo
        com maior sobreposição de faces, e reaproveita o id desse grupo
        quando possível. Backup do índice antes, uma vez por versão.
        """
        import numpy as np
        with self._trava:
            faces = list(self._faces())
            if not faces:
                self.dados["versao_agrupamento"] = VERSAO_AGRUPAMENTO
                return {"ok": True, "pessoas": 0}
            if self.arquivo.is_file():
                backup = self.arquivo.with_name(
                    f"rostos-antes-reagrupar-v{VERSAO_AGRUPAMENTO}.json")
                if not backup.is_file():
                    backup.write_bytes(self.arquivo.read_bytes())
            embs = np.array([f["emb"] for f in faces], dtype=float)
            media = embs.mean(axis=0)
            centrados = embs - media
            normas = np.linalg.norm(centrados, axis=1, keepdims=True)
            centrados = centrados / np.where(normas == 0, 1.0, normas)
            # qualidade primeiro: nota alta e rosto grande viram semente
            ordem = sorted(range(len(faces)), key=lambda i: (
                0 if (faces[i].get("nota", 0) >= 0.85
                      and min(faces[i]["caixa"][2], faces[i]["caixa"][3]) >= 60) else 1,
                -(faces[i].get("nota", 0)
                  * min(min(faces[i]["caixa"][2], faces[i]["caixa"][3]), 200))))
            somas = []          # soma dos vetores centrados por grupo
            tamanhos = []
            fotos_do_grupo = []  # cannot-link: caminhos já no grupo
            grupo_de = [-1] * len(faces)
            grupos_da_foto = {}  # caminho -> grupos já com rosto dessa foto
            matriz = np.zeros((0, embs.shape[1]))
            for i in ordem:
                v = centrados[i]
                caminho = faces[i]["caminho"]
                melhor, melhor_nota = -1, LIMIAR_AGRUPAR
                if len(somas):
                    notas = matriz @ v
                    for g in grupos_da_foto.get(caminho, ()):  # cannot-link
                        notas[g] = -1.0
                    g = int(np.argmax(notas))
                    if notas[g] > melhor_nota:
                        melhor, melhor_nota = g, float(notas[g])
                if melhor < 0:
                    somas.append(v.copy()); tamanhos.append(1)
                    fotos_do_grupo.append({caminho})
                    grupo_de[i] = len(somas) - 1
                    grupos_da_foto.setdefault(caminho, []).append(grupo_de[i])
                    matriz = np.vstack([matriz, v]) if len(matriz) else v.reshape(1, -1).copy()
                else:
                    grupo_de[i] = melhor
                    somas[melhor] += v; tamanhos[melhor] += 1
                    fotos_do_grupo[melhor].add(caminho)
                    grupos_da_foto.setdefault(caminho, []).append(melhor)
                    c = somas[melhor]
                    matriz[melhor] = c / (float(np.linalg.norm(c)) or 1.0)
            # fusão de centroides parecidos, também com cannot-link
            pai = list(range(len(somas)))
            def raiz(x):
                while pai[x] != x:
                    pai[x] = pai[pai[x]]; x = pai[x]
                return x
            if len(somas) > 1:
                sims = matriz @ matriz.T
                arestas = [(float(sims[a, b]), a, b)
                           for a in range(len(somas)) for b in range(a + 1, len(somas))
                           if sims[a, b] >= LIMIAR_FUNDIR]
                for _, a, b in sorted(arestas, reverse=True):
                    ra, rb = raiz(a), raiz(b)
                    if ra == rb or fotos_do_grupo[ra] & fotos_do_grupo[rb]:
                        continue
                    ca = somas[ra] / (float(np.linalg.norm(somas[ra])) or 1.0)
                    cb = somas[rb] / (float(np.linalg.norm(somas[rb])) or 1.0)
                    if float(ca @ cb) < LIMIAR_FUNDIR:
                        continue
                    somas[ra] += somas[rb]; tamanhos[ra] += tamanhos[rb]
                    fotos_do_grupo[ra] |= fotos_do_grupo[rb]
                    pai[rb] = ra
            # monta grupos novos preservando metadados dos antigos
            antigos = self.dados["pessoas"]
            dono_antigo = {}
            for p in antigos:
                for fid in p["faces"]:
                    dono_antigo[fid] = p
            membros = {}
            for i, f in enumerate(faces):
                membros.setdefault(raiz(grupo_de[i]), []).append(i)
            usados = set()
            novas = []
            for g, idxs in sorted(membros.items(), key=lambda kv: -len(kv[1])):
                sobreposicao = {}
                for i in idxs:
                    p = dono_antigo.get(faces[i]["id"])
                    if p:
                        sobreposicao[p["id"]] = sobreposicao.get(p["id"], 0) + 1
                # metadado: grupo antigo nomeado/pet/ignorado com maior
                # sobreposição; senão o de maior sobreposição qualquer
                por_id = {p["id"]: p for p in antigos}
                candidatos = sorted(sobreposicao.items(), key=lambda kv: -kv[1])
                escolhido = next((por_id[pid] for pid, _ in candidatos
                                  if por_id[pid].get("nome")
                                  or por_id[pid].get("tipo", "pessoa") != "pessoa"),
                                 por_id[candidatos[0][0]] if candidatos else None)
                pid = escolhido["id"] if escolhido and escolhido["id"] not in usados \
                    else uuid.uuid4().hex[:12]
                usados.add(pid)
                soma = somas[g]
                centro_centrado = soma / (float(np.linalg.norm(soma)) or 1.0)
                novas.append({
                    "id": pid,
                    "nome": escolhido.get("nome", "") if escolhido else "",
                    "nascimento": escolhido.get("nascimento", "") if escolhido else "",
                    "tipo": escolhido.get("tipo", "pessoa") if escolhido else "pessoa",
                    "faces": [faces[i]["id"] for i in idxs],
                    "centroide": [round(float(x), 5)
                                  for x in self._centroide([faces[i]["emb"] for i in idxs])],
                    "centroide_centrado": [round(float(x), 5) for x in centro_centrado],
                })
            self.dados["pessoas"] = novas
            self.dados["media_global"] = [round(float(x), 6) for x in media]
            self.dados["versao_agrupamento"] = VERSAO_AGRUPAMENTO
            self.salvar()
            return {"ok": True, "pessoas": len(novas), "faces": len(faces)}

    def precisa_reagrupar(self):
        return (self.dados.get("versao_agrupamento", 1) < VERSAO_AGRUPAMENTO
                and any(r.get("faces") for r in self.dados["arquivos"].values()))

    def reagrupar_em_segundo_plano(self):
        """Na abertura, índice antigo reagrupa sozinho (sem reler fotos)."""
        if not self.precisa_reagrupar() or self.estado["rodando"]:
            return {"ok": True, "precisava": False}
        self.estado = {**self.estado, "rodando": True, "etapa": "agrupando pessoas"}
        def rodar():
            try:
                self.reagrupar()
                self.estado["etapa"] = "pronto"
            except Exception as e:
                self.estado["erro"] = str(e)
            finally:
                self.estado["rodando"] = False
        threading.Thread(target=rodar, daemon=True).start()
        return {"ok": True, "precisava": True}

    # ---------- varredura de rostos (incremental, pausável) ----------
    def iniciar(self, itens):
        """itens: lista de dicts do índice (caminho, bytes, modificado...)."""
        if self.estado["rodando"]:
            return {"erro": "A busca de rostos já está rodando."}
        if not self.disponivel():
            return {"erro": "Motor de rostos indisponível (OpenCV/modelos)."}
        pendentes = []
        for it in itens:
            reg = self.dados["arquivos"].get(it["caminho"])
            if reg and reg.get("bytes") == it["bytes"] and reg.get("modificado") == it.get("modificado"):
                continue
            pendentes.append(it)
        # some do índice o que não existe mais na pasta varrida
        atuais = {it["caminho"] for it in itens}
        for caminho in list(self.dados["arquivos"]):
            if caminho not in atuais and not Path(caminho).exists():
                del self.dados["arquivos"][caminho]
        self.estado = {"rodando": True, "pausado": False, "total": len(pendentes),
                       "feitos": 0, "rostos": 0, "erro": None,
                       "etapa": "procurando rostinhos"}
        fio = threading.Thread(target=self._rodar, args=(pendentes,), daemon=True)
        fio.start()
        return {"ok": True, "pendentes": len(pendentes),
                "ja_indexados": len(itens) - len(pendentes)}

    def _rodar(self, pendentes):
        try:
            for n, it in enumerate(pendentes):
                while self.estado["pausado"]:
                    time.sleep(0.3)
                caminho = Path(it["caminho"])
                faces = []
                largura = altura = None
                try:
                    img = self._imagem(caminho)
                    if img is not None:
                        # dimensões JÁ com orientação EXIF aplicada — é
                        # nesse espaço que as caixas dos rostos vivem
                        altura, largura = img.shape[:2]
                    faces = self.detectar(img)
                except Exception:
                    faces = []
                with self._trava:
                    self.dados["arquivos"][it["caminho"]] = {
                        "bytes": it["bytes"], "modificado": it.get("modificado"),
                        "largura": largura, "altura": altura,
                        "faces": faces}
                    base = hashlib.sha1(it["caminho"].encode()).hexdigest()[:12]
                    for i, f in enumerate(faces):
                        self._atribuir({"id": f"{base}:{i}", **f})
                    self.estado["feitos"] = n + 1
                    self.estado["rostos"] += len(faces)
                    if (n + 1) % 25 == 0:
                        self._recalcular_centroides()
                        self.salvar()
            self.estado["etapa"] = "agrupando pessoas"
            self.reagrupar()
            self.estado["etapa"] = "pronto"
        except Exception as e:  # nunca derruba o programa
            self.estado["erro"] = str(e)
        finally:
            self.estado["rodando"] = False
            self.estado["pausado"] = False

    def pausar(self, pausar=True):
        if self.estado["rodando"]:
            self.estado["pausado"] = pausar
        return self.status()

    def status(self):
        total_faces = sum(len(r.get("faces", [])) for r in self.dados["arquivos"].values())
        return {**self.estado, "arquivos_indexados": len(self.dados["arquivos"]),
                "total_rostos": total_faces,
                "pessoas": len([p for p in self.dados["pessoas"] if p.get("tipo") == "pessoa"])}

    # ---------- pessoas ----------
    def pessoas(self, tipo="pessoa"):
        por_id = {f["id"]: f for f in self._faces()}
        saida = []
        for p in self.dados["pessoas"]:
            if p.get("tipo", "pessoa") != tipo:
                continue
            faces = [por_id[i] for i in p["faces"] if i in por_id]
            if not faces:
                continue
            capa = max(faces, key=lambda f: f["caixa"][2] * f["caixa"][3])
            saida.append({
                "id": p["id"], "nome": p.get("nome", ""),
                "nascimento": p.get("nascimento", ""), "tipo": tipo,
                "rostos": len(faces),
                "fotos": len({f["caminho"] for f in faces}),
                "capa": {"caminho": capa["caminho"], "caixa": capa["caixa"]},
            })
        saida.sort(key=lambda p: -p["fotos"])
        return saida

    def fotos_da_pessoa(self, pessoa_id):
        por_id = {f["id"]: f for f in self._faces()}
        for p in self.dados["pessoas"]:
            if p["id"] == pessoa_id:
                return sorted({por_id[i]["caminho"] for i in p["faces"] if i in por_id})
        return []

    def faces_da_pessoa(self, pessoa_id):
        """Melhor rosto da pessoa em cada foto, para o destaque na tela.

        Devolve {caminho: {caixa, nota, largura, altura}} — caixa e
        dimensões no espaço da foto já girada pela orientação EXIF
        (o mesmo que a miniatura mostra). largura/altura podem vir
        None em índice antigo; quem chama completa lendo o cabeçalho.
        """
        por_id = {f["id"]: f for f in self._faces()}
        for p in self.dados["pessoas"]:
            if p["id"] != pessoa_id:
                continue
            melhor = {}
            for fid in p["faces"]:
                f = por_id.get(fid)
                if not f:
                    continue
                # maior e mais nítido vence (print com rostinho
                # minúsculo perde para a foto de verdade)
                qualidade = f.get("nota", 0) * min(f["caixa"][2], f["caixa"][3])
                atual = melhor.get(f["caminho"])
                if atual is None or qualidade > atual["_qualidade"]:
                    reg = self.dados["arquivos"].get(f["caminho"], {})
                    melhor[f["caminho"]] = {
                        "caixa": f["caixa"], "nota": f.get("nota", 0),
                        "largura": reg.get("largura"), "altura": reg.get("altura"),
                        "_qualidade": qualidade}
            for v in melhor.values():
                del v["_qualidade"]
            return melhor
        return {}

    def nomear(self, pessoa_id, nome, nascimento=""):
        for p in self.dados["pessoas"]:
            if p["id"] == pessoa_id:
                p["nome"] = (nome or "").strip()
                if nascimento:
                    p["nascimento"] = nascimento
                self.salvar()
                return {"ok": True}
        return {"erro": "pessoa não encontrada"}

    def juntar(self, ids):
        """Junta fases: os grupos viram uma pessoa só (nome/nascimento do 1º nomeado)."""
        with self._trava:
            return self._juntar(ids)

    def _juntar(self, ids):
        grupos = [p for p in self.dados["pessoas"] if p["id"] in ids]
        if len(grupos) < 2:
            return {"erro": "escolha dois rostinhos"}
        destino = next((p for p in grupos if p.get("nome")), grupos[0])
        for p in grupos:
            if p is destino:
                continue
            for fid in p["faces"]:
                if fid not in destino["faces"]:
                    destino["faces"].append(fid)
            if not destino.get("nascimento") and p.get("nascimento"):
                destino["nascimento"] = p["nascimento"]
            self.dados["pessoas"].remove(p)
        destino["tipo"] = "pessoa"
        self._recalcular_centroides()
        self.salvar()
        por_id = {f["id"]: f for f in self._faces()}
        fotos = len({por_id[i]["caminho"] for i in destino["faces"] if i in por_id})
        return {"ok": True, "id": destino["id"], "nome": destino.get("nome", ""),
                "fotos": fotos, "rostos": len(destino["faces"])}

    def definir_tipo(self, pessoa_id, tipo):
        """tipo: pessoa | pet | ignorado ('não é pessoa')."""
        if tipo not in ("pessoa", "pet", "ignorado"):
            return {"erro": "tipo inválido"}
        for p in self.dados["pessoas"]:
            if p["id"] == pessoa_id:
                p["tipo"] = tipo
                self.salvar()
                return {"ok": True}
        return {"erro": "pessoa não encontrada"}

    # ---------- achar por foto ----------
    def achar_por_embedding(self, emb, limiar=LIMIAR_ACHAR):
        """Fotos onde essa pessoa aparece, da mais parecida para a menos."""
        melhor_por_foto = {}
        for f in self._faces():
            nota = self._cosseno(emb, f["emb"])
            if nota >= limiar and nota > melhor_por_foto.get(f["caminho"], 0):
                melhor_por_foto[f["caminho"]] = nota
        grupos = []
        for p in self.dados["pessoas"]:
            nota = self._cosseno(emb, p["centroide"])
            if nota >= limiar:
                grupos.append({"id": p["id"], "nome": p.get("nome", ""),
                               "tipo": p.get("tipo", "pessoa"), "semelhanca": round(nota, 3)})
        fotos = [{"caminho": c, "semelhanca": round(n, 3)}
                 for c, n in sorted(melhor_por_foto.items(), key=lambda kv: -kv[1])]
        return {"fotos": fotos, "grupos": sorted(grupos, key=lambda g: -g["semelhanca"])}
