# -*- coding: utf-8 -*-
"""Demo de ponta a ponta do api-mock-contrato.

Sobe o mock gerado do contrato, roda o robô-exemplo contra ele, mostra a requisição
inválida sendo recusada, o modo caos, a verificação nos dois sentidos, o detector de
deriva e a reprodução sem rede. Determinístico: mesma saída em toda execução.
"""
from __future__ import annotations

import json
import os
import socket
import sys

from api_mock_contrato import caos as mod_caos
from api_mock_contrato import contrato as mod_contrato
from api_mock_contrato import deriva as mod_deriva
from api_mock_contrato import exemplos, verificacao
from api_mock_contrato.cliente import RoboPedidos, pedido_exemplo
from api_mock_contrato.esquema import validar
from api_mock_contrato.gravacao import (TransporteGravacao, TransporteHttp,
                                        TransporteReproducao)
from api_mock_contrato.servidor import MockDoContrato

RAIZ = os.path.dirname(os.path.abspath(__file__))
CONTRATO = os.path.join(RAIZ, "contratos", "fornecedor-pedidos.json")
CAOS_RUIM = os.path.join(RAIZ, "caos", "dia-ruim.json")
FIXTURE = os.path.join(RAIZ, "fixtures", "pedido-real-2026-12-19.json")
SAIDAS = os.path.join(RAIZ, "saidas")


class RelogioFalso:
    """Substitui time.sleep no robô: conta a espera em vez de gastá-la."""

    def __init__(self):
        self.total = 0.0

    def __call__(self, segundos):
        self.total += segundos


def linha(titulo):
    print(f"\n--- {titulo} ---")


def main():
    print("api-mock-contrato — o mock nasce do contrato e e tao rigido quanto o "
          "fornecedor deveria ser")

    # ---------------- 1. contrato ----------------
    linha("1. contrato declarado (subconjunto de OpenAPI, lido com biblioteca padrao)")
    ct = mod_contrato.carregar(CONTRATO)
    print(f"[OK] {ct.titulo} v{ct.versao}: {len(ct.rotas)} rotas, "
          f"{len(ct.componentes)} componentes")
    for r in ct.rotas:
        codigos = "/".join(sorted(r.respostas))
        params = len(r.parametros)
        corpo = "corpo" if r.requisicao else "-"
        print(f"     {r.metodo:<5} {r.caminho:<36} {codigos:<19} {params} param  {corpo}")
    print(f"[OK] checagem de sanidade do contrato: {len(mod_contrato.checar(ct))} problemas")

    # ---------------- 2. mock gerado ----------------
    linha("2. servidor mock GERADO do contrato (nenhuma resposta escrita a mao)")
    cruzados = 0
    for r in ct.rotas:
        for status in sorted(r.respostas):
            schema = r.schema_resposta(status)
            amostra = exemplos.gerar(schema, ct.componentes, 20261222, f"{r.chave}:{status}")
            assert not validar(amostra, schema, ct.componentes), (r.chave, status)
            cruzados += 1
    print(f"[OK] gerador x validador: {cruzados} exemplos gerados do schema passam no schema")

    relatorio = verificacao.Relatorio()
    relogio = RelogioFalso()

    with MockDoContrato(ct) as mock:
        print(f"[OK] mock no ar em {mock.base} — rotas e schemas vieram do arquivo do contrato")
        transporte = TransporteHttp(mock.base)
        robo = RoboPedidos(transporte, ct, dormir=relogio, relatorio=relatorio)

        # ------------ 3. caminho feliz ------------
        linha("3. robo-exemplo no dia bom")
        ch = robo.criar_pedido(pedido_exemplo())
        p = ch.corpo
        print(f"[OK] POST /v1/pedidos -> {ch.status} | {p['id']} status={p['status']} "
              f"total=R$ {p['valor_total']:.2f} prazo={p['prazo_entrega']}d")
        ch2 = robo.consultar(p["id"])
        print(f"[OK] GET  /v1/pedidos/{p['id']} -> {ch2.status} | resposta valida "
              f"contra o schema Pedido")
        ch3 = robo.listar(pagina=1)
        print(f"[OK] GET  /v1/pedidos?pagina=1 -> {ch3.status} | "
              f"{len(ch3.corpo['itens'])} de {ch3.corpo['total']} pedidos")
        ch4 = robo.cancelar(p["id"])
        print(f"[OK] POST /v1/pedidos/{p['id']}/cancelar -> {ch4.status} | "
              f"status={ch4.corpo['status']}")

        # ------------ 4. requisicao invalida ------------
        linha("4. requisicao invalida: o mock de contrato RECUSA o que o mock a mao aceitaria")
        torto = {
            "cnpj_cliente": "12.345.678/0001-99",
            "itens": [
                {"sku": "SKU-10001", "quantidade": 0, "preco_unitario": 129.90},
                {"sku": "10477", "quantidade": 1, "preco_unitario": "45.50"},
            ],
            "entrega": {"cep": "01310100"},
            "urgente": True,
        }
        cru = RoboPedidos(transporte, ct, dormir=relogio, relatorio=relatorio,
                          autoverificar=False)
        ch5 = cru.criar_pedido(torto)
        print(f"[ERRO] POST /v1/pedidos -> {ch5.status} {ch5.corpo['erro']}: "
              f"{ch5.corpo['mensagem']}")
        for d in ch5.corpo["detalhes"]:
            print(f"       {d['campo']:<34} {d['problema']}")
        antes = transporte.chamadas
        ch6 = robo.criar_pedido(torto)
        print(f"[WARN] mesmo pedido, robo que se autoverifica: {ch6.erro}")
        print(f"[OK] chamadas de rede gastas nessa tentativa: {transporte.chamadas - antes} "
              f"— barrou antes de sair")

        # ------------ 5. modo caos ------------
        linha("5. modo caos declarado: o mesmo robo contra o fornecedor no dia ruim")

    caos = mod_caos.carregar(CAOS_RUIM)
    print(f"[OK] roteiro de caos com {len(caos.roteiro)} eventos declarados em "
          f"caos/dia-ruim.json")
    with MockDoContrato(ct, caos=caos) as mock:
        transporte2 = TransporteHttp(mock.base)
        robo2 = RoboPedidos(transporte2, ct, dormir=relogio, relatorio=relatorio)
        ch = robo2.criar_pedido(pedido_exemplo(referencia="PED-0002"))
        pid = ch.corpo["id"]
        print(f"[OK] POST /v1/pedidos -> {ch.status} | {pid} criado sem incidente")
        for i in range(1, 6):
            c = robo2.consultar(pid)
            eventos = ", ".join(c.eventos) or "sem evento"
            if c.ok:
                print(f"[OK] GET consulta #{i} -> {c.status} em {c.tentativas} tentativa(s) "
                      f"| caos: {eventos}")
            else:
                print(f"[ERRO] GET consulta #{i} -> {c.status} | caos: {eventos} | "
                      f"{len(c.div_volta)} campo fora do contrato")
                for d in c.div_volta:
                    print(f"       campo apontado: {d.caminho} — {d.detalhe}")
        print(f"[OK] o robo esperou {robo2.esperou:.1f}s de Retry-After + recuo, "
              f"{relogio.total:.2f}s no total (relogio simulado)")

    # ------------ 6. verificacao nos dois sentidos ------------
    linha("6. verificacao de contrato nos dois sentidos")
    print(f"     ida  (robo -> fornecedor): {relatorio.ida_ok} conformes, "
          f"{relatorio.ida_falha} fora do contrato")
    print(f"     volta (fornecedor -> robo): {relatorio.volta_ok} conformes, "
          f"{relatorio.volta_falha} fora do contrato")
    for l in relatorio.linhas()[:6]:
        print(f"     {l}")
    print(f"[WARN] {len(relatorio.achados)} divergencia(s), cada uma com o caminho do campo")

    # ------------ 7. deriva ------------
    linha("7. detector de deriva: resposta real gravada em 19/12 x contrato v1.4.0")
    derivas = mod_deriva.detectar_em_arquivo(ct, "Pedido", FIXTURE)
    res = mod_deriva.resumo(derivas)
    for d in derivas:
        print(f"     {d}")
    print(f"[ERRO] {res['total']} derivas, {res['quebram']} quebram o robo — o fornecedor "
          f"mudou e nao avisou")

    # ------------ 8. gravar e reproduzir ------------
    linha("8. gravar e reproduzir: o teste nao pode depender do ambiente do fornecedor")
    os.makedirs(SAIDAS, exist_ok=True)
    cassete = os.path.join(SAIDAS, "cassete-pedidos.json")
    with MockDoContrato(ct) as mock:
        gravador = TransporteGravacao(TransporteHttp(mock.base), cassete)
        robo3 = RoboPedidos(gravador, ct, dormir=relogio)
        alvo = robo3.criar_pedido(pedido_exemplo(referencia="PED-0003")).corpo["id"]
        robo3.consultar(alvo)
        robo3.listar(pagina=1)
        gravador.salvar()
    tamanho = os.path.getsize(cassete)
    print(f"[OK] gravadas {len(gravador.interacoes)} interacoes em saidas/cassete-pedidos.json "
          f"({tamanho} bytes)")

    original = socket.socket

    def sem_rede(*a, **k):
        raise RuntimeError("abriu socket na reproducao")

    socket.socket = sem_rede
    try:
        fita = TransporteReproducao(cassete)
        robo4 = RoboPedidos(fita, ct, dormir=relogio)
        r1 = robo4.criar_pedido(pedido_exemplo(referencia="PED-0003"))
        r2 = robo4.consultar(alvo)
    finally:
        socket.socket = original
    print(f"[OK] reproduzido com socket.socket desligado: {fita.chamadas} chamadas, "
          f"{r1.status} e {r2.status}, mesmo id {r1.corpo['id']}")
    print(f"[OK] resposta reproduzida ainda e validada contra o contrato: "
          f"{len(r2.div_volta)} divergencias")

    # ------------ resumo ------------
    linha("resumo")
    print(f"[OK] 1 contrato -> {len(ct.rotas)} rotas de mock, {cruzados} exemplos e "
          f"2 sentidos de verificacao")
    print(f"[ERRO] {relatorio.ida_falha} requisicoes do robo fora do contrato — recusadas "
          f"pelo mock, nao aceitas em silencio")
    print(f"[ERRO] {relatorio.volta_falha} resposta do mock fora do contrato no modo caos — "
          f"apontada com caminho do campo")
    print(f"[ERRO] {res['quebram']} derivas que quebram o robo na resposta real de 19/12")
    print("[OK] mock a mao aceita qualquer coisa; mock de contrato so aceita o contrato")


if __name__ == "__main__":
    sys.exit(main())
