"""Leitura e checagem do contrato declarado (subconjunto de OpenAPI em JSON).

O contrato é a única fonte da verdade do repositório: o mock nasce dele, o robô valida
por ele e o detector de deriva compara o fornecedor real com ele.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .esquema import TIPOS_VALIDOS, FORMATOS, resolver


class ContratoInvalido(Exception):
    """O contrato não passa na própria checagem de sanidade."""


@dataclass
class Rota:
    """Uma operação declarada: método, caminho, parâmetros, requisição e respostas."""

    metodo: str
    caminho: str
    resumo: str = ""
    parametros: list = field(default_factory=list)
    requisicao: dict | None = None
    respostas: dict = field(default_factory=dict)
    regex: re.Pattern = field(init=False, repr=False)

    def __post_init__(self):
        partes = re.split(r"(\{[a-z_]+\})", self.caminho)
        montado = ""
        for parte in partes:
            if parte.startswith("{"):
                montado += f"(?P<{parte[1:-1]}>[^/]+)"
            else:
                montado += re.escape(parte)
        self.regex = re.compile(f"^{montado}$")

    @property
    def chave(self) -> str:
        return f"{self.metodo} {self.caminho}"

    def casar(self, caminho: str):
        """Devolve o dicionário de parâmetros de caminho, ou None se a rota não casa."""
        m = self.regex.match(caminho)
        return m.groupdict() if m else None

    def status_sucesso(self) -> str:
        """Menor status 2xx declarado — é a resposta que o mock gera por padrão."""
        ok = sorted(s for s in self.respostas if s.startswith("2"))
        if not ok:
            raise ContratoInvalido(f"rota {self.chave} não declara resposta 2xx")
        return ok[0]

    def schema_resposta(self, status) -> dict | None:
        resp = self.respostas.get(str(status))
        return resp.get("schema") if resp else None


@dataclass
class Contrato:
    """Contrato inteiro: componentes reutilizáveis + rotas."""

    titulo: str
    versao: str
    componentes: dict
    rotas: list

    def rota(self, metodo: str, caminho: str):
        """Casa (rota, params). Se só o caminho casar, devolve (None, 405)."""
        caminho_puro = caminho.split("?", 1)[0]
        metodo_errado = False
        for r in self.rotas:
            params = r.casar(caminho_puro)
            if params is None:
                continue
            if r.metodo == metodo.upper():
                return r, params
            metodo_errado = True
        return (None, 405) if metodo_errado else (None, 404)

    def por_chave(self, chave: str) -> Rota:
        for r in self.rotas:
            if r.chave == chave:
                return r
        raise KeyError(chave)

    def componente(self, nome: str) -> dict:
        if nome not in self.componentes:
            raise KeyError(nome)
        return self.componentes[nome]


def carregar(caminho: str) -> Contrato:
    """Lê o contrato do disco e roda a checagem de sanidade antes de devolver."""
    with open(caminho, encoding="utf-8") as f:
        bruto = json.load(f)
    return de_dict(bruto)


def de_dict(bruto: dict) -> Contrato:
    rotas = [Rota(**r) for r in bruto["rotas"]]
    contrato = Contrato(
        titulo=bruto["titulo"],
        versao=bruto["versao"],
        componentes=bruto.get("componentes", {}),
        rotas=rotas,
    )
    problemas = checar(contrato)
    if problemas:
        raise ContratoInvalido("; ".join(problemas))
    return contrato


def checar(contrato: Contrato) -> list:
    """Contrato quebrado vira mock quebrado. Melhor falhar aqui do que às 3h da manhã."""
    problemas = []
    for nome, schema in contrato.componentes.items():
        problemas.extend(_checar_schema(schema, contrato.componentes, f"componente {nome}"))
    vistas = set()
    for rota in contrato.rotas:
        if rota.metodo != rota.metodo.upper():
            problemas.append(f"rota {rota.chave}: método deve ser maiúsculo")
        if rota.chave in vistas:
            problemas.append(f"rota {rota.chave}: declarada duas vezes")
        vistas.add(rota.chave)
        nomes_caminho = set(re.findall(r"\{([a-z_]+)\}", rota.caminho))
        declarados = {p["nome"] for p in rota.parametros if p.get("em") == "caminho"}
        for faltando in nomes_caminho - declarados:
            problemas.append(
                f"rota {rota.chave}: parâmetro de caminho {{{faltando}}} não declarado")
        for p in rota.parametros:
            if p.get("em") not in ("caminho", "consulta", "cabecalho"):
                problemas.append(f"rota {rota.chave}: parâmetro {p['nome']} com 'em' inválido")
            problemas.extend(_checar_schema(
                p["schema"], contrato.componentes, f"{rota.chave} param {p['nome']}"))
        if rota.requisicao:
            problemas.extend(_checar_schema(
                rota.requisicao["schema"], contrato.componentes, f"{rota.chave} requisição"))
        if not any(s.startswith("2") for s in rota.respostas):
            problemas.append(f"rota {rota.chave}: sem resposta 2xx")
        for status, resp in rota.respostas.items():
            if not re.match(r"^[1-5]\d\d$", status):
                problemas.append(f"rota {rota.chave}: status {status} inválido")
            problemas.extend(_checar_schema(
                resp["schema"], contrato.componentes, f"{rota.chave} resposta {status}"))
    return problemas


def _checar_schema(schema: dict, componentes: dict, onde: str, visto=None) -> list:
    problemas = []
    visto = visto or set()
    try:
        schema = resolver(schema, componentes)
    except ValueError as exc:
        return [f"{onde}: {exc}"]
    tipo = schema.get("tipo")
    if tipo not in TIPOS_VALIDOS:
        return [f"{onde}: tipo {tipo!r} desconhecido"]
    if schema.get("formato") and schema["formato"] not in FORMATOS:
        problemas.append(f"{onde}: formato {schema['formato']!r} desconhecido")
    if tipo == "texto" and "padrao" in schema and "exemplo" not in schema:
        # Sem exemplo o gerador não consegue produzir um valor que case com a regex —
        # e um mock que não sabe gerar o próprio exemplo não serve de mock.
        problemas.append(f"{onde}: texto com 'padrao' precisa de 'exemplo'")
    if tipo == "texto" and "padrao" in schema and "exemplo" in schema:
        if not re.match(schema["padrao"], schema["exemplo"]):
            problemas.append(f"{onde}: 'exemplo' não casa com o próprio 'padrao'")
    if tipo == "objeto":
        props = schema.get("propriedades", {})
        for nome in schema.get("obrigatorios", []):
            if nome not in props:
                problemas.append(f"{onde}: obrigatório {nome!r} não está em propriedades")
        for nome, sub in props.items():
            chave = (id(sub), nome)
            if chave in visto:
                continue
            problemas.extend(
                _checar_schema(sub, componentes, f"{onde}.{nome}", visto | {chave}))
    if tipo == "lista":
        if "itens" not in schema:
            problemas.append(f"{onde}: lista sem 'itens'")
        else:
            problemas.extend(
                _checar_schema(schema["itens"], componentes, f"{onde}[]", visto))
    return problemas
