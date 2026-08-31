"""Verificação de contrato nos DOIS sentidos.

Ida  (robô -> fornecedor): o robô manda exatamente o que prometeu mandar?
Volta (fornecedor -> robô): o que voltou é o que o contrato diz que volta?

Quase todo mundo testa só a volta, e só na hora que quebra. A ida é a que evita o
suporte de duas semanas com o fornecedor jurando que o payload chegou torto.
"""
from __future__ import annotations

from .esquema import Divergencia, converter_texto, validar


def verificar_requisicao(contrato, metodo, caminho, cabecalhos=None, corpo=None):
    """Devolve (rota, divergências) para o que o robô está prestes a enviar."""
    cabecalhos = cabecalhos or {}
    caminho_puro, _, consulta = caminho.partition("?")
    rota, achado = contrato.rota(metodo, caminho_puro)
    if rota is None:
        motivo = "método não permitido nesta rota" if achado == 405 \
            else "rota não declarada no contrato"
        return None, [Divergencia(f"{metodo} {caminho_puro}", "rota", motivo)]

    params_caminho = rota.casar(caminho_puro) or {}
    pares = {}
    for item in filter(None, consulta.split("&")):
        chave, _, valor = item.partition("=")
        pares.setdefault(chave, valor)

    div = []
    for p in rota.parametros:
        onde, nome = p["em"], p["nome"]
        fonte = {"caminho": params_caminho, "consulta": pares,
                 "cabecalho": cabecalhos}[onde]
        bruto = fonte.get(nome)
        alvo = f"{onde}.{nome}"
        if bruto is None:
            if p.get("obrigatorio"):
                div.append(Divergencia(alvo, "obrigatorio", "parâmetro obrigatório ausente"))
            continue
        valor, erro = converter_texto(str(bruto), p["schema"])
        if erro:
            div.append(Divergencia(alvo, "tipo", erro))
            continue
        div.extend(validar(valor, p["schema"], contrato.componentes, alvo))

    if rota.requisicao:
        if corpo is None:
            div.append(Divergencia("corpo", "obrigatorio", "corpo obrigatório ausente"))
        else:
            div.extend(validar(corpo, rota.requisicao["schema"],
                               contrato.componentes, "corpo"))
    elif corpo is not None:
        div.append(Divergencia("corpo", "nao_declarado",
                               "a rota não declara corpo de requisição"))
    return rota, div


def verificar_resposta(contrato, rota, status, corpo):
    """Divergências entre a resposta recebida e o que o contrato promete."""
    schema = rota.schema_resposta(status)
    if schema is None:
        declarados = ", ".join(sorted(rota.respostas))
        return [Divergencia(f"resposta[{status}]", "status_nao_declarado",
                            f"status {status} não está no contrato (declarados: {declarados})")]
    return validar(corpo, schema, contrato.componentes, "resposta")


class Relatorio:
    """Placar das duas direções, para o resumo do robô e para o portão do pipeline."""

    def __init__(self):
        self.ida_ok = 0
        self.ida_falha = 0
        self.volta_ok = 0
        self.volta_falha = 0
        self.achados = []

    def registrar(self, sentido, alvo, divergencias):
        if divergencias:
            if sentido == "ida":
                self.ida_falha += 1
            else:
                self.volta_falha += 1
            for d in divergencias:
                self.achados.append((sentido, alvo, d))
        else:
            if sentido == "ida":
                self.ida_ok += 1
            else:
                self.volta_ok += 1
        return divergencias

    @property
    def conforme(self) -> bool:
        return self.ida_falha == 0 and self.volta_falha == 0

    def linhas(self):
        """Linhas prontas para log: sentido, CAMINHO do campo e o problema."""
        return [f"{sentido:<5} {d.caminho:<32} {d.detalhe[:50]}"
                for sentido, _alvo, d in self.achados]
