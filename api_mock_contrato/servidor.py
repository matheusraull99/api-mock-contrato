"""Servidor mock GERADO do contrato (http.server da biblioteca padrão).

O que faz este mock diferente do mock escrito à mão:

1. ele valida a requisição contra o contrato e RECUSA o que não obedece — um mock que
   aceita qualquer coisa treina o robô errado e a falsa confiança só aparece em produção;
2. ele valida a própria resposta antes de enviar; se o que ele montou não obedece ao
   contrato, ele devolve 500 ``mock_incoerente`` em vez de mentir;
3. as rotas sem manipulador respondem o exemplo gerado do schema — ninguém escreveu
   payload de resposta à mão neste repositório.

A única exceção à regra 2 é o modo caos, que existe justamente para violar o contrato
de propósito e ver o robô reagir.
"""
from __future__ import annotations

import datetime as dt
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from . import exemplos
from .caos import aplicar as aplicar_caos
from .esquema import converter_texto, validar

BASE_RELOGIO = dt.datetime(2026, 12, 22, 9, 30, 0, tzinfo=dt.timezone.utc)


class Estado:
    """Estado em memória do fornecedor falso (relógio incluso, para ser determinístico)."""

    def __init__(self):
        self.pedidos = {}
        self.ordem = []
        self.registro = []
        self._contador = 0
        self._tique = 0
        self.trava = threading.Lock()

    def novo_id(self) -> str:
        self._contador += 1
        return f"PD-{self._contador:06d}"

    def agora(self) -> str:
        self._tique += 1
        marca = BASE_RELOGIO + dt.timedelta(seconds=self._tique)
        return marca.strftime("%Y-%m-%dT%H:%M:%SZ")


def _criar_pedido(estado: Estado, ctx: dict):
    corpo = ctx["corpo"]
    total = round(sum(i["quantidade"] * i["preco_unitario"] for i in corpo["itens"]), 2)
    pedido = {
        "id": estado.novo_id(),
        "status": "recebido",
        "cnpj_cliente": corpo["cnpj_cliente"],
        "itens": corpo["itens"],
        "valor_total": total,
        "prazo_entrega": corpo["entrega"]["prazo_maximo_dias"],
        "criado_em": estado.agora(),
    }
    estado.pedidos[pedido["id"]] = pedido
    estado.ordem.append(pedido["id"])
    return 201, pedido


def _obter_pedido(estado: Estado, ctx: dict):
    pid = ctx["caminho"]["pedido_id"]
    if pid not in estado.pedidos:
        return 404, {"erro": "nao_encontrado", "mensagem": f"pedido {pid} não existe"}
    return 200, estado.pedidos[pid]


def _listar_pedidos(estado: Estado, ctx: dict):
    pagina = ctx["consulta"].get("pagina", 1)
    status = ctx["consulta"].get("status")
    ids = [i for i in estado.ordem
           if status is None or estado.pedidos[i]["status"] == status]
    tamanho = 2
    fatia = ids[(pagina - 1) * tamanho: pagina * tamanho]
    return 200, {
        "itens": [estado.pedidos[i] for i in fatia],
        "pagina": pagina,
        "total": len(ids),
    }


def _cancelar_pedido(estado: Estado, ctx: dict):
    pid = ctx["caminho"]["pedido_id"]
    if pid not in estado.pedidos:
        return 404, {"erro": "nao_encontrado", "mensagem": f"pedido {pid} não existe"}
    pedido = estado.pedidos[pid]
    if pedido["status"] == "faturado":
        return 409, {"erro": "conflito",
                     "mensagem": f"pedido {pid} já faturado, não pode ser cancelado"}
    pedido["status"] = "cancelado"
    return 200, pedido


MANIPULADORES = {
    "POST /v1/pedidos": _criar_pedido,
    "GET /v1/pedidos/{pedido_id}": _obter_pedido,
    "GET /v1/pedidos": _listar_pedidos,
    "POST /v1/pedidos/{pedido_id}/cancelar": _cancelar_pedido,
}


def criar_handler(contrato, estado: Estado, caos=None, semente: int = 20261222,
                  dormir=time.sleep):
    """Fabrica a classe de handler amarrada a este contrato e a este estado."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "MockDoContrato/1.0"

        def log_message(self, *args):  # silêncio: o log de verdade é o do demo
            pass

        def do_GET(self):
            self._atender("GET")

        def do_POST(self):
            self._atender("POST")

        def do_PUT(self):
            self._atender("PUT")

        def do_DELETE(self):
            self._atender("DELETE")

        # ---------- fluxo principal ----------

        def _atender(self, metodo):
            partes = urlparse(self.path)
            rota, achado = contrato.rota(metodo, partes.path)
            if rota is None:
                self._responder_erro(
                    achado,
                    "rota_desconhecida" if achado == 404 else "metodo_nao_permitido",
                    f"{metodo} {partes.path} não está no contrato")
                return

            corpo_bruto = self._ler_corpo()
            div, ctx, erro_json = self._validar_entrada(rota, achado, partes, corpo_bruto)
            if erro_json:
                self._responder_erro(400, "json_invalido", erro_json)
                self._anotar(rota, metodo, partes.path, 400, 1, "")
                return
            if div:
                detalhes = [{"campo": d.caminho, "problema": d.detalhe} for d in div]
                self._responder_erro(400, "requisicao_invalida",
                                     f"{len(div)} campo(s) fora do contrato", detalhes)
                self._anotar(rota, metodo, partes.path, 400, len(div), "")
                return

            manipulador = MANIPULADORES.get(rota.chave)
            if manipulador:
                with estado.trava:
                    status, corpo = manipulador(estado, ctx)
            else:
                status = int(rota.status_sucesso())
                corpo = exemplos.gerar(rota.schema_resposta(status), contrato.componentes,
                                       semente, "resposta")

            # o mock confere a própria resposta antes de mandar
            schema = rota.schema_resposta(status)
            if schema is None:
                self._responder_erro(500, "mock_incoerente",
                                     f"status {status} não está no contrato de {rota.chave}")
                return
            proprias = validar(corpo, schema, contrato.componentes, "resposta")
            if proprias:
                detalhes = [{"campo": d.caminho, "problema": d.detalhe} for d in proprias]
                self._responder_erro(500, "mock_incoerente",
                                     "a resposta gerada viola o próprio contrato", detalhes)
                return

            evento = caos.proximo() if caos else {"tipo": "ok"}
            status, corpo, cabecalhos, atraso, rotulo = aplicar_caos(
                evento, status, corpo, {})
            if atraso:
                dormir(atraso)
            truncar = rotulo == "truncada"
            self._anotar(rota, metodo, partes.path, status, 0, rotulo)
            self._escrever(status, corpo, cabecalhos, truncar, rotulo)

        # ---------- auxiliares ----------

        def _ler_corpo(self):
            tamanho = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(tamanho) if tamanho else b""

        def _validar_entrada(self, rota, params_caminho, partes, corpo_bruto):
            div = []
            consulta_bruta = parse_qs(partes.query)
            ctx = {"caminho": {}, "consulta": {}, "corpo": None, "rota": rota}

            for p in rota.parametros:
                onde, nome = p["em"], p["nome"]
                if onde == "caminho":
                    bruto = params_caminho.get(nome)
                    prefixo = "caminho"
                elif onde == "consulta":
                    valores = consulta_bruta.get(nome)
                    bruto = valores[0] if valores else None
                    prefixo = "consulta"
                else:
                    bruto = self.headers.get(nome)
                    prefixo = "cabecalho"
                caminho_campo = f"{prefixo}.{nome}"
                if bruto is None:
                    if p.get("obrigatorio"):
                        div.append(_div(caminho_campo, "obrigatorio",
                                        "parâmetro obrigatório ausente"))
                    elif "padrao_valor" in p and prefixo in ("consulta", "caminho"):
                        ctx[prefixo][nome] = p["padrao_valor"]
                    continue
                valor, erro = converter_texto(bruto, p["schema"])
                if erro:
                    div.append(_div(caminho_campo, "tipo", erro))
                    continue
                div.extend(validar(valor, p["schema"], contrato.componentes, caminho_campo))
                if prefixo == "cabecalho":
                    continue
                ctx[prefixo][nome] = valor

            if rota.requisicao:
                if not corpo_bruto:
                    div.append(_div("corpo", "obrigatorio", "corpo obrigatório ausente"))
                else:
                    try:
                        ctx["corpo"] = json.loads(corpo_bruto.decode("utf-8"))
                    except (ValueError, UnicodeDecodeError) as exc:
                        return div, ctx, f"corpo não é JSON válido: {exc}"
                    div.extend(validar(ctx["corpo"], rota.requisicao["schema"],
                                       contrato.componentes, "corpo"))
            return div, ctx, None

        def _responder_erro(self, status, codigo, mensagem, detalhes=None):
            corpo = {"erro": codigo, "mensagem": mensagem}
            if detalhes:
                corpo["detalhes"] = detalhes
            self._escrever(status, corpo, {}, False, "")

        def _escrever(self, status, corpo, cabecalhos, truncar, rotulo):
            dados = json.dumps(corpo, ensure_ascii=False).encode("utf-8")
            if truncar:
                dados = dados[: max(1, len(dados) // 2)]
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(dados)))
            if rotulo:
                self.send_header("X-Mock-Caos", rotulo)
            for k, v in cabecalhos.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(dados)

        def _anotar(self, rota, metodo, caminho, status, recusas, rotulo):
            estado.registro.append({
                "rota": rota.chave, "metodo": metodo, "caminho": caminho,
                "status": status, "recusas": recusas, "caos": rotulo,
            })

    return Handler


def _div(caminho, codigo, detalhe):
    from .esquema import Divergencia
    return Divergencia(caminho, codigo, detalhe)


class ServidorSilencioso(ThreadingHTTPServer):
    """Cliente que fecha a conexão no meio é rotina; não é para poluir o log do demo."""

    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


class MockDoContrato:
    """Sobe o mock numa porta livre e devolve a URL base."""

    def __init__(self, contrato, caos=None, semente=20261222, dormir=time.sleep):
        self.contrato = contrato
        self.estado = Estado()
        self.caos = caos
        handler = criar_handler(contrato, self.estado, caos, semente, dormir)
        self.httpd = ServidorSilencioso(("127.0.0.1", 0), handler)
        self.porta = self.httpd.server_address[1]
        self._thread = None

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.porta}"

    def __enter__(self):
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()
        if self._thread:
            self._thread.join(timeout=5)
        return False
