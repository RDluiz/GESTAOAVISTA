import calendar
import json
import os
import logging
import re
import sqlite3
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)


def _get_runtime_dir() -> Path:
    """Pasta do sistema. Desde 29/10/2026 é SEMPRE a pasta do código
    (caminhos.RAIZ) — não depende mais da pasta de onde o sistema foi aberto.
    A regra antiga ("cwd, se tiver config.json") existia para o desktop, que
    não é mais usado, e podia abrir o banco de outra pasta sem avisar."""
    return Path(__file__).resolve().parent

# Whitelist para prevenção de SQL Injection em operações dinâmicas
# Índice FTS5 de busca em vendas — DESLIGADO por decisão medida, não por acaso.
#
# ---- Por que isso já deu errado duas vezes ----
#
# (1) A versão original pedia `tokenize='portuguese unicode61'`. Não existe
#     tokenizer "portuguese" no FTS5: o SQLite responde `no such tokenizer`,
#     o CREATE falhava inteiro e um `except: pass` engolia o erro. A tabela
#     nunca foi criada em nenhuma instalação; toda busca caiu no LIKE desde
#     sempre. O sintoma era "busca lenta", nunca um erro visível.
#
# (2) A 1ª correção (30/07/2026) trocou para `unicode61 remove_diacritics 2`.
#     Tokenizer válido — e semântica DIFERENTE da busca atual. `unicode61`
#     casa PALAVRA INTEIRA; `LIKE '%termo%'` casa SUBSTRING. Medido nas
#     65.692 vendas reais:
#
#         termo        unicode61      LIKE (comportamento atual)
#         CONTRATO        24.242    64.343
#         2024            11.143    14.858
#         NE                  58    17.532
#         xlsx                 0    65.692   <- busca por arquivo zerava
#
#     Ligar assim trocaria em silêncio o resultado de toda busca do sistema.
#     Isso é regressão disfarçada de otimização.
#
# ---- Estado atual ----
#
# `trigram` (SQLite >= 3.34) é o ÚNICO tokenizer do FTS5 com semântica de
# substring — o único que reproduz o LIKE. Verificado termo a termo no banco
# real: idêntico em todos os termos com 3+ caracteres, com UMA exceção
# conhecida, medida e documentada abaixo.
#
# EXCEÇÃO — termo de busca com acento e caixa diferente da dos dados.
#
# O `LIKE` do SQLite só é case-insensitive para ASCII: ele equipara `a`/`A`,
# mas NÃO equipara `ã`/`Ã`. O tokenizer trigram faz case-folding Unicode.
# Então o trigram acha coisas que o LIKE não acha:
#
#     termo         trigram    LIKE
#     licitação          58       0     <- dados gravados como "LICITAÇÃO"
#     pregão            635       0     <- dados gravados como "PREGÃO"
#     LICITAÇÃO          58      58     idêntico
#     licitacao       1.465   1.465     idêntico (sem acento: ASCII)
#
# A divergência é sempre no sentido de o FTS achar MAIS, nunca menos — ou
# seja, ligar o índice não esconde resultado, só passa a encontrar registro
# que a busca por LIKE deixava escapar por causa da caixa do acento. É
# defensável como melhoria, mas é MUDANÇA DE COMPORTAMENTO: se alguém
# depende da contagem exata de uma busca, ela sobe.
#
# Não há como fazer o LIKE do SQLite dobrar acento sem a extensão ICU.
# Registrado aqui em vez de "corrigido" porque o comportamento do trigram é
# o que o usuário provavelmente espera.
#
# Custo: +62% no tamanho do banco (99 MB -> 161 MB), porque indexa cada
# trigrama de cada célula de texto. Ganho: busca seletiva de ~22 ms para
# ~1 ms. Como 22 ms é imperceptível para quem usa, o custo não se paga hoje.
#
# Para ligar: mude para True e reinicie. O índice se constrói sozinho (~2 s),
# `buscar_vendas_por_termo` passa a usá-lo, e termos de 1-2 caracteres seguem
# pelo LIKE (o trigram não indexa abaixo de 3 caracteres). Vale a pena se
# `vendas` crescer para a casa dos milhões e a busca passar a incomodar.
#
# Desligar de novo é seguro: o índice antigo é removido no próximo boot.
FTS_VENDAS_HABILITADO = False

TABELAS_PERMITIDAS = frozenset([
    "vendas", "contratos", "ajustes_estoque", "pacientes_vendas",
    "contratos_info_extra", "temp_vendas", "clientes_unificados",
    "cache_reservas", "cache_contratos", "cache_relatorio_final",
    "cache_auditoria", "titulos", "app_meta", "pncp_cruzamentos", "pncp_uasg",
    "reme_itens", "pncp_vigilancia", "pncp_pca", "pncp_oportunidades",
    "produtos_prioritarios",
])
CAMPOS_INFO_CONTRATO = frozenset([
    "qtd_pacientes",
    "estoque_manual",
    "estoque_secretaria",
    "estoque_secretaria_data",
    "estoque_calculado",
    "cmm_override",
    "prioridade",
    "oportunidade",
])

# ── Chave de contratos_info_extra: (cnpj_orgao, contrato, descricao) ──────
# CORRIGIDO em 07/12/2026 (item 10 dos riscos): a chave era só (contrato,
# descricao). O mesmo número de contrato existe em órgãos diferentes — no
# dados.db de 07/12, 2.185 números de contrato aparecem em mais de um CNPJ e
# 647 pares (contrato, item) também —, então o CMM digitado para o "001/2025"
# de SP aparecia no "001/2025" de PE, e editar um sobrescrevia o outro.
#
# O CNPJ entra na chave sem espaço nas pontas e sem . / -: é o que a junção
# calcula em SQL sobre contratos.cnpj (a mesma expressão do resto do sistema,
# ver busca_por_orgao.py). As duas regras precisam dar o mesmo texto, senão o
# dado extra some da tela sem erro nenhum — por isso o TRIM do SQLite (que só
# tira espaço) é espelhado por strip(" "), e não por strip().
SQL_CHAVE_CNPJ = "REPLACE(REPLACE(REPLACE(TRIM(COALESCE({}, '')), '.', ''), '/', ''), '-', '')"

# Marca no app_meta: a migração do esquema antigo já rodou neste banco. As
# linhas que ela deixou sem CNPJ (ambíguas ou sem contrato) não são
# reavaliadas depois: se o contrato de um dos órgãos sair da planilha, a
# linha não pode ir sozinha para o outro — o valor pode ter sido digitado
# para o que saiu.
MARCA_MIGRACAO_INFO_EXTRA = "info_extra_cnpj_migrado_em"


def chave_cnpj(valor) -> str:
    """O CNPJ como entra na chave de contratos_info_extra (ver SQL_CHAVE_CNPJ)."""
    if valor is None:
        return ""
    try:
        if pd.isna(valor):
            return ""
    except (TypeError, ValueError):
        pass
    return str(valor).strip(" ").replace(".", "").replace("/", "").replace("-", "")


def _decidir_cnpj(candidatos: dict):
    """O CNPJ de uma linha antiga: o único órgão que tem aquele (contrato,
    item), ou None quando são zero ou mais de um — nesse caso a migração não
    adivinha."""
    return next(iter(candidatos)) if len(candidatos) == 1 else None


# Serializa salvar_dataframe no processo (ver comentário lá — cache em dobro).
_LOCK_SALVAR_DATAFRAME = threading.Lock()


def caminho_banco_principal() -> Path:
    """O dados.db que o sistema abre — a MESMA regra do DatabaseManager.
    Usado pelo backup, para nunca copiar um banco e usar outro."""
    return Path(DatabaseManager._resolve_db_path("dados.db"))


class DatabaseManager:
    def __init__(self, db_path="dados.db"):
        self.db_path = str(self._resolve_db_path(db_path))
        # Registra QUAL arquivo foi aberto. O incidente dos dois bancos passou
        # meses invisível justamente porque nada dizia isso em lugar nenhum —
        # o sistema abria um dados.db qualquer conforme o cwd e seguia calado.
        # Uma linha no log por inicialização torna a próxima divergência óbvia.
        try:
            _tam = os.path.getsize(self.db_path) / (1024 * 1024)
            logging.getLogger(__name__).info(f"Banco: {self.db_path} ({_tam:.0f} MB)")
        except OSError:
            logging.getLogger(__name__).info(f"Banco: {self.db_path} (novo)")
        # RLock (reentrant) serializa escritas concorrentes de múltiplas threads.
        # RLock permite que a mesma thread adquira o lock novamente (ex: inserir_contratos → salvar_info_contrato).
        self._write_lock = threading.RLock()
        # Backup ANTES da migração de contratos_info_extra para a chave por
        # órgão (pedido do Luiz, 07/12/2026). Precisa vir antes do init_db,
        # que acrescenta a coluna cnpj_orgao: o zip guarda a tabela antiga.
        self._backup_migracao_info_extra = None
        try:
            if self._info_extra_no_esquema_antigo():
                self._backup_migracao_info_extra = self._backup_antes_de_migrar("info_extra_cnpj")
        except Exception as e:
            logging.getLogger(__name__).error(
                f"Backup antes da migração de contratos_info_extra falhou: {e}. "
                f"A migração dos CNPJs fica para a próxima subida.")
            self._backup_migracao_info_extra = e
        self.init_db()
        try:
            self._preencher_cnpj_info_extra()
        except Exception as e:
            logging.getLogger(__name__).error(
                f"Migração de contratos_info_extra para a chave por órgão falhou: {e}. "
                f"Nada foi gravado; ela roda de novo na próxima subida.")
        # Restaura backup em arquivo (caso o banco seja novo/tenha sido apagado)
        try:
            self.restaurar_contratos_info_extra_de_arquivo()
        except Exception:
            pass

    def _extras_json_path(self) -> Path:
        # CORRIGIDO em 07/12/2026: o JSON mora ao lado do banco que ele
        # protege. Antes ficava na pasta do sistema, qualquer que fosse o
        # banco: todo teste com `db_vazio` importava as linhas reais do
        # arquivo de produção, e um teste que gravasse dado extra gravaria
        # nele. Em produção é o mesmo arquivo (o dados.db fica na pasta do
        # sistema).
        return Path(self.db_path).parent / "contratos_info_extra_backup.json"

    def _ler_backup_extras(self) -> dict:
        path = self._extras_json_path()
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
            return {}
        except Exception:
            return {}

    def _gravar_backup_extras(self, data: dict) -> None:
        # Arquivo provisório + troca (07/12/2026): a migração da chave
        # reescreve o arquivo inteiro, e uma queda no meio da gravação direta
        # deixaria um JSON cortado — que a leitura trata como vazio.
        path = self._extras_json_path()
        tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    def _chave_extra(self, cnpj: str, contrato: str, descricao: str) -> str:
        # Sem CNPJ, a chave antiga (contrato||descricao): são as entradas de
        # antes de 07/12/2026 que a migração não conseguiu atribuir a um órgão.
        base = f"{str(contrato or '').strip()}||{str(descricao or '').strip()}"
        return f"{cnpj}||{base}" if cnpj else base

    def _backup_upsert_extra(self, cnpj: str, contrato: str, descricao: str, campos: dict) -> None:
        """Upsert em arquivo JSON para sobreviver a exclusão do dados.db."""
        contrato = str(contrato or "").strip()
        descricao = str(descricao or "").strip()
        if not cnpj or not contrato or not descricao:
            return
        data = self._ler_backup_extras()
        key = self._chave_extra(cnpj, contrato, descricao)
        row = data.get(key, {"cnpj_orgao": cnpj, "contrato": contrato, "descricao": descricao})
        for k, v in (campos or {}).items():
            row[k] = v
        data[key] = row
        self._gravar_backup_extras(data)

    def restaurar_contratos_info_extra_de_arquivo(self) -> tuple[bool, str]:
        """Restaura infos extras a partir do arquivo JSON (se existir)."""
        data = self._ler_backup_extras()
        if not data:
            return True, "Sem backup para restaurar."
        # Upsert no banco
        # SEGURANÇA: campos é derivado de CAMPOS_INFO_CONTRATO (whitelist imutável).
        # Nomes de coluna não podem ser parametrizados; f-string é intencional e seguro aqui.
        try:
            with self._write_lock:
                with self._conn_scope() as conn:
                    cur = conn.cursor()
                    for _, row in data.items():
                        contrato = str(row.get("contrato") or "").strip()
                        descricao = str(row.get("descricao") or "").strip()
                        if not contrato or not descricao:
                            continue
                        # Entrada de antes de 07/12/2026 sem órgão: volta para
                        # a linha sem CNPJ, a mesma em que a migração a deixou.
                        cnpj = chave_cnpj(row.get("cnpj_orgao"))
                        cur.execute("SELECT id FROM contratos_info_extra WHERE cnpj_orgao=? AND contrato=? AND descricao=?",
                                    (cnpj, contrato, descricao))
                        ex = cur.fetchone()
                        # Apenas campos da whitelist (imutável), exceto as chaves
                        campos = {k: row.get(k) for k in CAMPOS_INFO_CONTRATO if k not in ("contrato", "descricao") and k in row}
                        if ex:
                            sets = ", ".join([f"{k} = ?" for k in campos.keys()])
                            # CORRIGIDO em 07/12/2026 (Fase 4A-2): esta restauração
                            # roda a CADA subida e regravava data_atualizacao mesmo
                            # sem mudança nenhuma — a data virava "a última vez que
                            # a API subiu". Agora só atualiza a linha em que algum
                            # campo difere do JSON (IS NOT trata NULL dos dois lados).
                            difere = " OR ".join([f"{k} IS NOT ?" for k in campos.keys()])
                            params = list(campos.values()) + [ex[0]] + list(campos.values())
                            if sets:
                                cur.execute(f"UPDATE contratos_info_extra SET {sets}, data_atualizacao=CURRENT_TIMESTAMP "
                                            f"WHERE id=? AND ({difere})", params)
                        else:
                            cols = ["cnpj_orgao", "contrato", "descricao"] + list(campos.keys())
                            placeholders = ", ".join(["?"] * len(cols))
                            params = [cnpj, contrato, descricao] + list(campos.values())
                            cur.execute(f"INSERT INTO contratos_info_extra ({', '.join(cols)}) VALUES ({placeholders})", params)
                    conn.commit()
            return True, f"Backup restaurado: {len(data)} registros."
        except Exception as e:
            return False, str(e)

    # ── Migração de contratos_info_extra para a chave por órgão (07/12/2026) ──

    def _info_extra_no_esquema_antigo(self) -> bool:
        """A tabela existe sem a coluna cnpj_orgao e tem linhas: esta subida
        vai migrar, e o backup tem de sair antes."""
        conn = self.get_connection()
        try:
            cols = [r[1] for r in conn.execute("PRAGMA table_info(contratos_info_extra)")]
            if not cols or "cnpj_orgao" in cols:
                return False
            return conn.execute("SELECT COUNT(*) FROM contratos_info_extra").fetchone()[0] > 0
        finally:
            conn.close()

    def _backup_antes_de_migrar(self, rotulo: str) -> Path:
        """Zip do banco em Backups/, ao lado dele: backup_antes_<rotulo>_<data>.zip.

        A cópia mora em `backup_auto.backup_antes_de_migrar` desde 07/12/2026
        (Fase 3): o web_users.db usa a mesma. Levanta exceção se não der.
        """
        from backup_auto import backup_antes_de_migrar
        return backup_antes_de_migrar(Path(self.db_path), rotulo)

    @staticmethod
    def _candidatos_info_extra(conn) -> dict:
        """(contrato, item) -> {CNPJ da chave: (CNPJ como na planilha, órgão, UF)}.

        Com o TRIM e a expressão do CNPJ da junção de carregar_contratos_gerencial:
        uma linha só recebe o CNPJ que a junção de fato vai casar."""
        mapa = {}
        sql = (f"SELECT TRIM(contrato), TRIM(descricao), {SQL_CHAVE_CNPJ.format('cnpj')}, "
               f"cnpj, orgao, uf_cliente FROM contratos")
        for ct, ds, chave, cnpj, orgao, uf in conn.execute(sql):
            if not chave or ct is None or ds is None:
                continue
            mapa.setdefault((ct, ds), {}).setdefault(
                chave, (str(cnpj).strip(), str(orgao or "").strip(), str(uf or "").strip()))
        return mapa

    def _preencher_cnpj_info_extra(self) -> dict | None:
        """Põe o CNPJ do órgão nas linhas de contratos_info_extra que estão sem ele.

        Regra (pedido do Luiz, 07/12/2026): o CNPJ vem do contrato quando o par
        (contrato, item) existe em UM só órgão. Com mais de um, não adivinha: a
        linha fica sem CNPJ — fora de todas as telas, porque a junção não casa
        linha sem CNPJ — e entra no relatório com os valores e os órgãos
        candidatos, para alguém digitar de novo no órgão certo. Sem contrato
        correspondente (saiu da planilha ou mudou de grafia), o mesmo. Nada é
        apagado.

        Roda na subida, uma vez por banco (MARCA_MIGRACAO_INFO_EXTRA no
        app_meta), depois do backup. Tudo numa transação: se cair no meio,
        nada fica gravado e a próxima subida refaz. O JSON de backup dos
        extras é convertido pela mesma regra, depois do COMMIT.
        """
        conn = self.get_connection()
        conn.isolation_level = None  # BEGIN IMMEDIATE / COMMIT explícitos
        conn.row_factory = sqlite3.Row
        marca_sql = "SELECT 1 FROM app_meta WHERE chave = ?"
        try:
            pendentes = conn.execute(
                "SELECT COUNT(*) FROM contratos_info_extra WHERE cnpj_orgao = ''").fetchone()[0]
            if not pendentes or conn.execute(marca_sql, (MARCA_MIGRACAO_INFO_EXTRA,)).fetchone():
                return None
            backup = self._backup_migracao_info_extra
            if isinstance(backup, Exception):
                return None  # o backup desta subida falhou (já está no log): não migra sem ele
            if backup is None:
                # Retomada depois de uma queda, ou banco que recebeu as linhas
                # antigas do JSON: o backup sai agora, antes de mexer.
                backup = self._backup_migracao_info_extra = self._backup_antes_de_migrar("info_extra_cnpj")

            conn.execute("BEGIN IMMEDIATE")
            try:
                if conn.execute(marca_sql, (MARCA_MIGRACAO_INFO_EXTRA,)).fetchone():
                    conn.execute("ROLLBACK")  # outro processo migrou enquanto o backup rodava
                    return None
                candidatos = self._candidatos_info_extra(conn)
                res = {"examinadas": 0, "preenchidas": 0, "ambiguas": [], "sem_contrato": [], "conflitos": []}
                linhas = conn.execute(
                    "SELECT * FROM contratos_info_extra WHERE cnpj_orgao = '' ORDER BY id").fetchall()
                for linha in linhas:
                    res["examinadas"] += 1
                    cands = candidatos.get((linha["contrato"], linha["descricao"]), {})
                    cnpj = _decidir_cnpj(cands)
                    if cnpj is None:
                        res["ambiguas" if cands else "sem_contrato"].append((dict(linha), cands))
                        continue
                    ja_existe = conn.execute(
                        "SELECT id FROM contratos_info_extra WHERE cnpj_orgao = ? AND contrato = ? AND descricao = ?",
                        (cnpj, linha["contrato"], linha["descricao"])).fetchone()
                    if ja_existe:
                        res["conflitos"].append((dict(linha), cands))
                        continue
                    conn.execute("UPDATE contratos_info_extra SET cnpj_orgao = ? WHERE id = ?", (cnpj, linha["id"]))
                    res["preenchidas"] += 1
                conn.execute(
                    "INSERT INTO app_meta(chave, valor) VALUES(?, datetime('now', 'localtime')) "
                    "ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
                    (MARCA_MIGRACAO_INFO_EXTRA,))
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
        finally:
            conn.close()

        res["json"] = self._migrar_json_extras(candidatos)
        res["backup"] = backup
        res["relatorio"] = self._relatorio_info_extra(res)
        log = logging.getLogger(__name__)
        pend = len(res["ambiguas"]) + len(res["sem_contrato"]) + len(res["conflitos"])
        msg = (f"contratos_info_extra na chave por órgão: CNPJ preenchido em {res['preenchidas']} "
               f"de {res['examinadas']} linha(s); {len(res['ambiguas'])} ambígua(s), "
               f"{len(res['sem_contrato'])} sem contrato, {len(res['conflitos'])} em conflito. "
               f"Backup: {backup}. Relatório: {res['relatorio']}")
        (log.warning if pend else log.info)(msg)
        return res

    def _migrar_json_extras(self, candidatos: dict) -> dict:
        """Converte as entradas antigas (contrato||item) do JSON de backup pela
        regra da migração. A que não tem órgão único fica como está — e a
        restauração a devolve à mesma linha sem CNPJ."""
        data = self._ler_backup_extras()
        res = {"total": len(data), "convertidas": 0, "mantidas": 0, "erro": None}
        novo = {}
        for chave, row in data.items():
            if chave_cnpj(row.get("cnpj_orgao")):
                novo[chave] = row
                continue
            ct = str(row.get("contrato") or "").strip()
            ds = str(row.get("descricao") or "").strip()
            cnpj = _decidir_cnpj(candidatos.get((ct, ds), {}))
            nova = self._chave_extra(cnpj, ct, ds) if cnpj else None
            if nova and nova not in data and nova not in novo:
                novo[nova] = dict(row, cnpj_orgao=cnpj)
                res["convertidas"] += 1
            else:
                novo[chave] = row
                res["mantidas"] += 1
        if res["convertidas"]:
            try:
                self._gravar_backup_extras(novo)
            except Exception as e:
                res["erro"] = str(e)
                logging.getLogger(__name__).error(f"JSON de backup dos extras não convertido: {e}")
        return res

    def _relatorio_info_extra(self, res: dict):
        """logs/migracao_info_extra_cnpj_<data>.txt, ao lado do banco."""
        from datetime import datetime

        def valores(linha):
            partes = []
            for k, v in linha.items():
                if k in ("id", "cnpj_orgao", "contrato", "descricao", "data_atualizacao"):
                    continue
                if v is None or str(v).strip() == "" or (k == "qtd_pacientes" and v == 0):
                    continue
                partes.append(f"{k}={v}")
            return ", ".join(partes) or "(sem valores)"

        def bloco(titulo, itens):
            if not itens:
                return []
            out = ["", titulo]
            for linha, cands in itens:
                out.append(f"  id {linha['id']} | contrato {linha['contrato']} | item {linha['descricao']} "
                           f"| {valores(linha)}")
                for cnpj_fmt, orgao, uf in cands.values():
                    out.append(f"      {cnpj_fmt}  {orgao} ({uf})")
            return out

        agora = datetime.now()
        j = res["json"]
        linhas = [
            f"Migração de contratos_info_extra para a chave (CNPJ do órgão, contrato, item) — "
            f"{agora:%d/%m/%Y %H:%M:%S}",
            f"Banco: {self.db_path}",
            f"Backup antes da migração: {res['backup']}",
            "",
            f"Linhas sem CNPJ examinadas: {res['examinadas']}",
            f"CNPJ preenchido: {res['preenchidas']}",
            f"Ambíguas (mais de um órgão): {len(res['ambiguas'])}",
            f"Sem contrato correspondente: {len(res['sem_contrato'])}",
            f"Conflito (já havia linha do órgão): {len(res['conflitos'])}",
            f"JSON de backup: {j['total']} entradas, {j['convertidas']} convertida(s), "
            f"{j['mantidas']} mantida(s) sem CNPJ" + (f" — ERRO ao gravar: {j['erro']}" if j["erro"] else ""),
        ]
        linhas += bloco("AMBÍGUAS — o contrato e o item existem em mais de um órgão. A linha ficou sem CNPJ "
                        "e não aparece em nenhuma tela. Para resolver: no CMM (Por Contrato), ache o "
                        "contrato no órgão certo e digite os valores de novo.", res["ambiguas"])
        linhas += bloco("SEM CONTRATO CORRESPONDENTE — o contrato e o item não estão mais na planilha de "
                        "contratos (ou mudaram de grafia). A linha ficou sem CNPJ, fora das telas, "
                        "como já estava.", res["sem_contrato"])
        linhas += bloco("CONFLITO — o órgão único já tinha uma linha própria para o contrato e o item. "
                        "A antiga ficou sem CNPJ; a do órgão vale.", res["conflitos"])
        try:
            pasta = Path(self.db_path).parent / "logs"
            pasta.mkdir(exist_ok=True)
            caminho = pasta / f"migracao_info_extra_cnpj_{agora:%Y%m%d_%H%M%S}.txt"
            caminho.write_text("\n".join(linhas) + "\n", encoding="utf-8")
            return caminho
        except OSError as e:
            logging.getLogger(__name__).error(f"Relatório da migração de contratos_info_extra não gravado: {e}")
            return None

    @staticmethod
    def _resolve_db_path(db_path):
        """Resolve o caminho do banco de forma DETERMINÍSTICA.

        Ordem de precedência:
          1. caminho absoluto passado explicitamente ao construtor;
          2. variável de ambiente ONCOPROD_DB (definida no .env);
          3. a pasta do sistema (`_get_runtime_dir()`).

        29/10/2026: ONCOPROD_DB RELATIVO passa a valer, resolvido a partir
        da pasta do sistema (antes era ignorado). Assim o .env nunca precisa
        de caminho fixo. O padrão (sem a variável) é a pasta do sistema, e o
        `.env` de produção não define mais a variável.

        Por que a variável de ambiente existe (incidente de 31/07/2026):
        o padrão era `"dados.db"` relativo, resolvido por `_get_runtime_dir()`,
        que devolve o `cwd` quando existe um `config.json` nele. O projeto
        tinha DUAS pastas com `config.json` (RESERVA e RESERVA_WEB), cada uma
        com o seu `dados.db` de 100 MB — então QUAL banco o sistema abria
        dependia da pasta de onde ele era iniciado. Ninguém tinha declarado
        isso, e nada detectava.

        O resultado apareceu em 31/07: a varredura do PNCP gravou em
        RESERVA_WEB (4.540 oportunidades) enquanto o desktop lia RESERVA
        (4.424). 116 oportunidades gravadas num banco que a interface não
        abria. Os dois bancos estavam idênticos no dia anterior.

        Com ONCOPROD_DB apontando para um caminho absoluto, o cwd deixa de
        influenciar. Mantenha o mesmo valor no `.env` de todas as pastas.
        """
        if isinstance(db_path, Path):
            p = db_path
        else:
            p = Path(str(db_path))
        if p.is_absolute():
            return p

        # Garante que o .env foi lido. `config.settings` faz isso no import,
        # mas DatabaseManager pode ser instanciado antes de qualquer import de
        # config (scripts soltos, testes, `python -c`). Sem isso, ONCOPROD_DB
        # estaria vazio justamente nos caminhos menos previsíveis.
        if "ONCOPROD_DB" not in os.environ:
            try:
                import config  # noqa: F401  (o import dispara _load_dotenv)
            except Exception:
                pass

        env_db = os.environ.get("ONCOPROD_DB", "").strip().strip('"').strip("'")
        if env_db:
            env_p = Path(env_db)
            # `Path.is_absolute()` é dependente da plataforma: um caminho
            # Windows ("C:\...") é considerado RELATIVO quando avaliado em
            # Linux, e vice-versa. Como o mesmo .env é lido pelo app Windows e
            # por ferramentas rodando em Linux, a detecção precisa cobrir as
            # duas formas — senão o aviso abaixo aponta o erro errado.
            _abs = (env_p.is_absolute()
                    or re.match(r'^[A-Za-z]:[\\/]', env_db) is not None   # C:\ ou C:/
                    or env_db.startswith('\\\\')                          # UNC \\servidor\share
                    or env_db.startswith('/'))
            # O .env é compartilhado entre o app (Windows) e ferramentas que
            # eventualmente leem o projeto em Linux. Um caminho "C:\..." não
            # significa nada fora do Windows: em POSIX o pathlib o trata como
            # UM nome de arquivo com barras invertidas dentro, cujo `.parent`
            # é "." — a guarda de pasta passaria e o sistema tentaria criar um
            # arquivo com esse nome literal.
            _win = re.match(r'^[A-Za-z]:[\\/]', env_db) is not None or env_db.startswith('\\\\')
            _outra_plataforma = (_win and os.name != 'nt') or (env_db.startswith('/') and os.name == 'nt')

            if _abs and not _outra_plataforma:
                # Só aceita se a PASTA existir. Um caminho absoluto com pasta
                # inexistente criaria um banco vazio em silêncio — pior que
                # cair no comportamento antigo, que ao menos acha um banco real.
                if env_p.parent.is_dir():
                    return env_p
                logging.getLogger(__name__).error(
                    f"ONCOPROD_DB aponta para pasta inexistente ({env_p.parent}); "
                    f"usando resolução relativa. Corrija o .env.")
            elif _outra_plataforma:
                logging.getLogger(__name__).warning(
                    f"ONCOPROD_DB={env_db!r} é caminho de outra plataforma "
                    f"(os.name={os.name!r}); ignorado nesta execução. "
                    f"No app Windows ele é usado normalmente.")
            elif not _abs:
                # Relativo: a partir da pasta do sistema, nunca do cwd.
                rel_p = _get_runtime_dir() / env_p
                if rel_p.parent.is_dir():
                    return rel_p
                logging.getLogger(__name__).error(
                    f"ONCOPROD_DB={env_db!r} aponta para pasta inexistente "
                    f"({rel_p.parent}); usando a pasta do sistema.")

        return _get_runtime_dir() / p

    def get_connection(self):
        conn = sqlite3.connect(self.db_path, timeout=30, check_same_thread=False)
        conn.execute("PRAGMA busy_timeout=30000")  # 30/10/2026 (B4): 10 s fazia rotinas desistirem
        return conn

    @contextmanager
    def _conn_scope(self):
        """Context manager que abre uma conexão, faz commit/rollback e SEMPRE
        fecha. Usar em vez de `with self._conn_scope() as conn:` — este
        último NÃO fecha a conexão em sqlite3 (só faz commit), causando
        vazamento de conexões a cada chamada.
        """
        conn = self.get_connection()
        try:
            with conn:  # commit em sucesso / rollback em exceção
                yield conn
        finally:
            conn.close()

    # Colunas que a busca por termo varre. Uma lista só, usada TANTO pelo
    # índice FTS quanto pelo fallback LIKE — se as duas divergirem, o
    # resultado da busca muda conforme o FTS esteja ligado ou não. Foi
    # exatamente esse o defeito da 1ª correção do FTS: indexava `contrato` mas
    # esquecia `arquivo_origem`, então buscar por nome de arquivo (".xlsx")
    # deixava de achar as 65.692 linhas e passava a achar zero.
    COLUNAS_BUSCA_VENDAS = ("empenho", "numero_nf", "contrato", "observacoes", "arquivo_origem")

    def _sincronizar_fts_vendas(self, cursor):
        """Cria/remove o índice FTS5 de vendas conforme FTS_VENDAS_HABILITADO.

        Ver o comentário de FTS_VENDAS_HABILITADO no topo do módulo para o
        histórico completo — em resumo: `trigram` é o único tokenizer do FTS5
        com semântica de substring, ou seja, o único que devolve o MESMO
        resultado que o `LIKE '%termo%'` que a busca sempre usou.
        """
        log = logging.getLogger(__name__)

        # Um FTS deixado por versão anterior com tokenizer sem semântica de
        # substring devolve MENOS linhas que a busca por LIKE. É pior que não
        # ter índice: responde errado em silêncio. Remove.
        try:
            row = cursor.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='vendas_fts'"
            ).fetchone()
            if row and 'trigram' not in (row[0] or '').lower():
                for t in ('vendas_fts_insert', 'vendas_fts_delete', 'vendas_fts_update'):
                    cursor.execute(f"DROP TRIGGER IF EXISTS {t}")
                cursor.execute("DROP TABLE IF EXISTS vendas_fts")
                log.warning("vendas_fts com tokenizer incompatível removido: devolvia "
                            "menos resultados que a busca por LIKE.")
        except Exception as e:
            log.warning(f"Checagem do vendas_fts antigo falhou: {e}")

        if not FTS_VENDAS_HABILITADO:
            return

        cols = ", ".join(self.COLUNAS_BUSCA_VENDAS)
        novos = ", ".join(f"new.{c}" for c in self.COLUNAS_BUSCA_VENDAS)
        velhos = ", ".join(f"old.{c}" for c in self.COLUNAS_BUSCA_VENDAS)
        try:
            ja_existia = cursor.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='vendas_fts'"
            ).fetchone() is not None

            cursor.execute(f"""
                CREATE VIRTUAL TABLE IF NOT EXISTS vendas_fts USING fts5(
                    {cols},
                    content='vendas', content_rowid='id',
                    tokenize="trigram"
                )
            """)

            # Popula o índice.
            #
            # A versão anterior decidia isso com `COUNT(*) FROM vendas_fts == 0`.
            # Isso NUNCA é 0 numa tabela FTS5 de conteúdo externo
            # (`content='vendas'`): o COUNT(*) é respondido pela tabela base,
            # não pelo índice — medido, retorna 65.692. Então o índice ficaria
            # vazio e todo MATCH devolveria zero, silenciosamente.
            # O comando correto em conteúdo externo é 'rebuild'.
            if not ja_existia:
                cursor.execute("INSERT INTO vendas_fts(vendas_fts) VALUES('rebuild')")

            cursor.execute(f"""
                CREATE TRIGGER IF NOT EXISTS vendas_fts_insert AFTER INSERT ON vendas BEGIN
                    INSERT INTO vendas_fts(rowid, {cols}) VALUES (new.id, {novos});
                END
            """)
            cursor.execute(f"""
                CREATE TRIGGER IF NOT EXISTS vendas_fts_delete AFTER DELETE ON vendas BEGIN
                    INSERT INTO vendas_fts(vendas_fts, rowid, {cols})
                    VALUES ('delete', old.id, {velhos});
                END
            """)
            cursor.execute(f"""
                CREATE TRIGGER IF NOT EXISTS vendas_fts_update AFTER UPDATE ON vendas BEGIN
                    INSERT INTO vendas_fts(vendas_fts, rowid, {cols})
                    VALUES ('delete', old.id, {velhos});
                    INSERT INTO vendas_fts(rowid, {cols}) VALUES (new.id, {novos});
                END
            """)
        except Exception as e:
            # Registra o motivo em vez de engolir — foi o `except: pass`
            # silencioso que escondeu por meses que o FTS nunca subia.
            log.warning(f"FTS5 nao disponivel, busca usara LIKE. Motivo: {e}")

    def reconstruir_fts(self) -> dict:
        """Reconstrói o índice FTS5 de vendas a partir da tabela base.

        Use quando a busca por termo parar de encontrar registros que existem
        (índice dessincronizado), ou uma única vez depois de atualizar para a
        versão que corrigiu o tokenizer do FTS. É seguro rodar quantas vezes
        quiser — só relê `vendas` e regrava o índice.
        """
        try:
            with self._write_lock:
                with self._conn_scope() as conn:
                    existe = conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='vendas_fts'"
                    ).fetchone()
                    if not existe:
                        return {"ok": False, "mensagem": "Tabela vendas_fts não existe. Reinicie o sistema para criá-la."}
                    conn.execute("INSERT INTO vendas_fts(vendas_fts) VALUES('rebuild')")
                    n = conn.execute("SELECT COUNT(*) FROM vendas").fetchone()[0]
            return {"ok": True, "mensagem": f"Índice de busca reconstruído sobre {n} vendas."}
        except Exception as e:
            return {"ok": False, "mensagem": str(e)}

    # Abaixo disto o VACUUM regrava o banco inteiro para quase nada (14/12/2026).
    FRACAO_LIVRE_PARA_VACUUM = 0.10

    def otimizar_banco(self, forcar: bool = True) -> dict:
        """Executa VACUUM + ANALYZE para reorganizar o banco e otimizar queries.
        VACUUM: recupera espaço não utilizado, recompacta o arquivo.
        ANALYZE: atualiza estatísticas para o planejador de queries do SQLite.

        CORRIGIDO em 14/12/2026: o VACUUM diário regravava o banco inteiro no
        WAL (dados.db 985 MB, -wal 996 MB), quase sempre para economizar 0%.
        A rotina chama com forcar=False: só compacta com mais de 10% livre
        (ou para ligar o auto_vacuum). Nos dois casos o WAL é esvaziado no fim.
        """
        try:
            with self._write_lock:
                conn = self.get_connection()
                try:
                    antes = self._get_db_size()
                    # auto_vacuum só pode ser ligado ANTES do VACUUM que
                    # reescreve o arquivo — depois disso o SQLite ignora. Com
                    # INCREMENTAL, páginas liberadas passam a ir para a
                    # freelist e podem ser devolvidas com
                    # `PRAGMA incremental_vacuum` sem reescrever 100 MB.
                    compactar = forcar
                    if not compactar:
                        modo = conn.execute("PRAGMA auto_vacuum").fetchone()[0]
                        livres = conn.execute("PRAGMA freelist_count").fetchone()[0]
                        total = conn.execute("PRAGMA page_count").fetchone()[0]
                        compactar = modo != 2 or livres > total * self.FRACAO_LIVRE_PARA_VACUUM
                    if compactar:
                        try:
                            conn.execute("PRAGMA auto_vacuum=INCREMENTAL")
                        except Exception:
                            pass
                        conn.execute("VACUUM")
                    conn.execute("ANALYZE")
                    conn.commit()
                    # Sem TRUNCATE o arquivo -wal fica no maior tamanho que já
                    # teve. Com leitor ativo ele não trunca; fica para amanhã.
                    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    depois = self._get_db_size()
                    economia = antes - depois
                    pct = round((economia / antes) * 100, 1) if antes > 0 else 0
                    return {
                        "ok": True,
                        "compactou": compactar,
                        "antes_mb": round(antes / (1024 * 1024), 1),
                        "depois_mb": round(depois / (1024 * 1024), 1),
                        "economia_mb": round(economia / (1024 * 1024), 1),
                        "economia_pct": pct,
                        "mensagem": (
                            f"Banco otimizado: {antes/(1024*1024):.1f}MB → {depois/(1024*1024):.1f}MB ({pct}% menor)."
                            if compactar else
                            f"Sem espaço a recuperar: banco não regravado ({antes/(1024*1024):.1f}MB)."),
                    }
                finally:
                    conn.close()
        except Exception as e:
            return {"ok": False, "mensagem": str(e)}

    def _get_db_size(self) -> int:
        """Retorna tamanho do arquivo do banco em bytes."""
        try:
            return os.path.getsize(self.db_path)
        except Exception:
            return 0

    # Pool de conexões de leitura por thread — evita abrir/fechar conexão
    # a cada requisição. Usado em carregar_vendas(), contar_vendas() etc.
    _thread_local = threading.local()

    def get_read_connection(self):
        """Retorna conexão de leitura cacheada por thread (WAL, RLock).
        NÃO feche — é reutilizada automaticamente.
        Para escritas, use get_connection() (abre/fecha normal)."""
        # Chaveado pelo caminho do banco (06/10/2026): o `threading.local` é
        # da CLASSE, então duas instâncias na mesma thread (testes, scripts de
        # cópia, agendador) dividiam a conexão — a segunda lia o banco da
        # primeira. Achado ao escrever tests/test_escopo_antes_da_copia.py.
        conns = getattr(self._thread_local, '_read_conns', None)
        if conns is None:
            conns = self._thread_local._read_conns = {}
        conn = conns.get(self.db_path)
        if conn is None:
            conn = sqlite3.connect(self.db_path, timeout=30, check_same_thread=False)
            conn.execute("PRAGMA busy_timeout=30000")  # 30/10/2026 (B4): 10 s fazia rotinas desistirem
            conns[self.db_path] = conn
        return conn

    def init_db(self):
        """Inicializa as tabelas do banco de dados se não existirem."""
        conn = self.get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA foreign_keys=ON")
        except Exception as e:
            logging.getLogger(__name__).warning(f"PRAGMA setup ignorado: {e}")
        # Tabela de Vendas
        # HASH_REGISTRO mantido mas sem UNIQUE, pois podem haver duplicatas legítimas (mesma NF/Item em linhas diferentes)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS vendas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                data_emissao DATE,
                produto TEXT,
                laboratorio TEXT,
                quantidade REAL,
                valor_total REAL,
                cliente TEXT,
                uf TEXT,
                arquivo_origem TEXT,
                data_importacao TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                hash_registro TEXT,
                numero_nf TEXT,
                serie_nf TEXT
            )
        ''')
        
        # Índices para performance
        # Cada CREATE INDEX roda isolado: 'contrato' e 'empenho' não existem mais
        # no schema atual de vendas (colunas antigas, substituídas por numero_nf/
        # serie_nf), e sem isolamento um único erro aqui derrubava a criação de
        # TODOS os índices seguintes, incluindo os válidos.
        for _sql in (
            'CREATE INDEX IF NOT EXISTS idx_vendas_data ON vendas(data_emissao)',
            'CREATE INDEX IF NOT EXISTS idx_vendas_prod_lab ON vendas(produto, laboratorio)',
            'CREATE INDEX IF NOT EXISTS idx_vendas_uf ON vendas(uf)',
            # Índices compostos para consultas frequentes (unificação de clientes e matching)
            'CREATE INDEX IF NOT EXISTS idx_vendas_uf_cliente ON vendas(uf, cliente)',
            'CREATE INDEX IF NOT EXISTS idx_vendas_contrato ON vendas(contrato)',
            # Índices para colunas buscadas com LIKE (ajudam buscas com prefixo e ORDER BY)
            'CREATE INDEX IF NOT EXISTS idx_vendas_empenho ON vendas(empenho)',
            'CREATE INDEX IF NOT EXISTS idx_vendas_numero_nf ON vendas(numero_nf)',
            'CREATE INDEX IF NOT EXISTS idx_vendas_cliente ON vendas(cliente)',
        ):
            try:
                cursor.execute(_sql)
            except Exception as e:
                logging.getLogger(__name__).warning(f"Índice vendas ignorado ({_sql}): {e}")
        # Índice FTS5 para busca full-text em vendas — DESLIGADO POR PADRÃO.
        #
        # ---- Histórico, porque isso já deu errado duas vezes ----
        #
        # (1) A versão original usava `tokenize='portuguese unicode61'`. Não
        # existe tokenizer "portuguese" no FTS5 — o SQLite responde
        # `no such tokenizer: portuguese`, o CREATE falhava inteiro e um
        # `except: pass` engolia o erro. A tabela vendas_fts NUNCA foi criada
        # em nenhuma instalação e toda busca caía no LIKE. O sintoma era
        # "busca lenta", nunca um erro.
        #
        # (2) A primeira correção (30/07/2026) trocou para
        # `unicode61 remove_diacritics 2` — tokenizer válido, mas com
        # SEMÂNTICA DIFERENTE do LIKE. unicode61 casa PALAVRA INTEIRA; o
        # `LIKE '%termo%'` casa SUBSTRING. Medido nas 65.692 vendas reais:
        #
        #     termo        unicode61      LIKE
        #     CONTRATO        24.242    64.343
        #     NE                  58    17.532
        #     xlsx                 0    65.692   <- busca por arquivo morria
        #
        # Ou seja: ligar o FTS assim TROCARIA silenciosamente o resultado de
        # toda busca do sistema. Isso é regressão, não otimização.
        #
        # ---- Estado atual ----
        #
        # O único tokenizer do FTS5 com semântica de substring é `trigram`
        # (SQLite >= 3.34). Com ele o resultado é IDÊNTICO ao do LIKE em
        # todos os termos com 3+ caracteres — verificado termo a termo. Custo:
        # +62% de tamanho do banco (99 MB -> 161 MB), porque indexa cada
        # trigrama de cada célula de texto.
        #
        # Como a busca por LIKE hoje leva ~22 ms (imperceptível para o
        # usuário), esse custo não se justifica sozinho. Então o índice fica
        # DESLIGADO e a busca segue pelo LIGA/LIKE, exatamente como sempre foi.
        #
        # Para ligar: mude FTS_VENDAS_HABILITADO para True e reinicie. O
        # índice é construído automaticamente (~2 s) e `buscar_vendas_por_termo`
        # passa a usá-lo, com fallback para LIKE em termos de 1-2 caracteres
        # (limite do trigram). Vale a pena se a tabela vendas crescer muito
        # (na casa dos milhões) e a busca começar a incomodar de fato.
        self._sincronizar_fts_vendas(cursor)

        # Verifica se coluna hash_registro e novas colunas existem (migração)
        for col, sql in [
            ("hash_registro", "ALTER TABLE vendas ADD COLUMN hash_registro TEXT"),
            ("numero_nf", "ALTER TABLE vendas ADD COLUMN numero_nf TEXT"),
            ("serie_nf", "ALTER TABLE vendas ADD COLUMN serie_nf TEXT"),
            ("observacoes", "ALTER TABLE vendas ADD COLUMN observacoes TEXT"),
            ("empenho", "ALTER TABLE vendas ADD COLUMN empenho TEXT"),
            ("modalidade", "ALTER TABLE vendas ADD COLUMN modalidade TEXT"),
            ("contrato", "ALTER TABLE vendas ADD COLUMN contrato TEXT"),
        ]:
            try:
                cursor.execute(f"SELECT {col} FROM vendas LIMIT 1")
            except sqlite3.OperationalError:
                try:
                    cursor.execute(sql)
                except sqlite3.OperationalError:
                    pass

        # CORRIGIDO em 10/11/2026: `idx_vendas_contrato` e `idx_vendas_empenho`
        # são tentados lá em cima, ANTES deste ALTER — num banco novo as
        # colunas ainda não existiam, o índice era "ignorado" com warning e só
        # nascia no 2º boot. Repetidos aqui, depois das colunas, o banco novo
        # (instalação em servidor) já sai completo. IF NOT EXISTS = idempotente.
        for _sql in (
            'CREATE INDEX IF NOT EXISTS idx_vendas_contrato ON vendas(contrato)',
            'CREATE INDEX IF NOT EXISTS idx_vendas_empenho ON vendas(empenho)',
        ):
            try:
                cursor.execute(_sql)
            except Exception as e:
                logging.getLogger(__name__).warning(f"Índice vendas ignorado ({_sql}): {e}")

        # Índice que faz o `INSERT OR IGNORE` de `inserir_vendas` valer alguma
        # coisa. Sem UNIQUE ele nunca ignorava nada, e reimportar a mesma
        # planilha duplicava a base inteira em silêncio.
        #
        # Tenta UNIQUE; se a base ainda tiver hashes repetidos, cria o índice
        # comum e segue — melhor subir sem a trava do que não subir. O log diz
        # o que fazer, e `promover_hash_para_unique()` fecha depois.
        try:
            cursor.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name='idx_vendas_hash'")
            if not cursor.fetchone():
                try:
                    cursor.execute('CREATE UNIQUE INDEX idx_vendas_hash ON vendas(hash_registro)')
                except sqlite3.IntegrityError:
                    cursor.execute('CREATE INDEX IF NOT EXISTS idx_vendas_hash ON vendas(hash_registro)')
                    logging.warning(
                        "vendas.hash_registro tem duplicatas: índice criado sem UNIQUE. "
                        "A deduplicação segue desligada até rodar promover_hash_para_unique().")
        except sqlite3.OperationalError:
            pass

        # Tabela de Ajustes de Estoque
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS ajustes_estoque (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                produto TEXT,
                laboratorio TEXT,
                cliente TEXT,
                quantidade_real REAL,
                data_ajuste TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_ajustes_prod_lab_cli ON ajustes_estoque(produto, laboratorio, cliente)')
        
        # Tabela de Nº Pacientes (Vendas - por produto/lab/cliente/uf)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS pacientes_vendas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                produto TEXT,
                laboratorio TEXT,
                cliente TEXT,
                uf TEXT,
                qtd_pacientes INTEGER DEFAULT 0,
                data_atualizacao TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cursor.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_pacientes_vendas ON pacientes_vendas(produto, laboratorio, cliente, uf)')
        
        # Migração: Adiciona coluna cliente se não existir
        try:
            cursor.execute("SELECT cliente FROM ajustes_estoque LIMIT 1")
        except sqlite3.OperationalError:
            try:
                cursor.execute("ALTER TABLE ajustes_estoque ADD COLUMN cliente TEXT")
            except sqlite3.OperationalError:
                pass
            
        # Tabela de Contratos (Base Importada)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS contratos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                contrato TEXT,
                cnpj TEXT,
                cod TEXT,
                orgao TEXT,
                uf_cliente TEXT,
                esfera TEXT,
                icms TEXT,
                loja TEXT,
                uf_loja TEXT,
                processo TEXT,
                modalidade TEXT,
                data_contrato TEXT,
                vigencia TEXT,
                item TEXT,
                descricao TEXT,
                principio_ativo TEXT,
                unidade_tratamento TEXT,
                laboratorio TEXT,
                qtd_contratada REAL,
                valor_unt REAL,
                vl_total REAL,
                desconto_cap TEXT,
                faturado REAL,
                saldo REAL,
                taxa_conversao TEXT,
                performance TEXT,
                prazo_entrega TEXT,
                regional TEXT,
                representante TEXT,
                validade_exigida TEXT,
                data_importacao TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Tabela de Informações Extras de Contratos (Pacientes e Estoque Manual)
        # Vínculo por Órgão (CNPJ) + Contrato + Item (Descrição) desde
        # 07/12/2026 — ver SQL_CHAVE_CNPJ no topo do módulo.
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS contratos_info_extra (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cnpj_orgao TEXT NOT NULL DEFAULT '',
                contrato TEXT,
                descricao TEXT,
                qtd_pacientes INTEGER DEFAULT 0,
                estoque_manual REAL DEFAULT NULL,
                estoque_secretaria REAL DEFAULT NULL,
                estoque_secretaria_data TIMESTAMP DEFAULT NULL,
                estoque_calculado REAL DEFAULT NULL,
                cmm_override REAL DEFAULT NULL,
                prioridade TEXT DEFAULT NULL,
                oportunidade TEXT DEFAULT NULL,
                data_atualizacao TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_contratos_vigencia ON contratos(vigencia)')
        # Junções por número de contrato — reservas e vendas apontam para cá.
        # Sem este índice cada checagem varre as 31 mil linhas: a consulta de
        # órfãos da auditoria passava de 45 s e precisou ser refeita em pandas.
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_contratos_contrato ON contratos(contrato)')
        # Par (órgão, molécula) — é a chave de todo o cruzamento com o PNCP.
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_contratos_cnpj_pa ON contratos(cnpj, principio_ativo)')
        # Migração: adiciona colunas novas em contratos_info_extra se não existirem
        for col, sql in [
            ("estoque_secretaria", "ALTER TABLE contratos_info_extra ADD COLUMN estoque_secretaria REAL DEFAULT NULL"),
            ("estoque_secretaria_data", "ALTER TABLE contratos_info_extra ADD COLUMN estoque_secretaria_data TIMESTAMP DEFAULT NULL"),
            ("estoque_calculado", "ALTER TABLE contratos_info_extra ADD COLUMN estoque_calculado REAL DEFAULT NULL"),
            ("cmm_override", "ALTER TABLE contratos_info_extra ADD COLUMN cmm_override REAL DEFAULT NULL"),
            ("prioridade", "ALTER TABLE contratos_info_extra ADD COLUMN prioridade TEXT DEFAULT NULL"),
            ("oportunidade", "ALTER TABLE contratos_info_extra ADD COLUMN oportunidade TEXT DEFAULT NULL"),
            # 07/12/2026: as linhas antigas nascem sem órgão ('') e recebem o
            # CNPJ em _preencher_cnpj_info_extra, logo depois do init_db.
            ("cnpj_orgao", "ALTER TABLE contratos_info_extra ADD COLUMN cnpj_orgao TEXT NOT NULL DEFAULT ''"),
        ]:
            try:
                cursor.execute(f"SELECT {col} FROM contratos_info_extra LIMIT 1")
            except sqlite3.OperationalError:
                try:
                    cursor.execute(sql)
                except sqlite3.OperationalError:
                    pass
        # A chave única era (contrato, descricao) — o índice antigo impediria
        # o mesmo contrato e item em dois órgãos. Depois da coluna, nunca antes.
        cursor.execute('DROP INDEX IF EXISTS idx_contratos_info')
        cursor.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_contratos_info_cnpj '
                       'ON contratos_info_extra(cnpj_orgao, contrato, descricao)')

        # Tabela de Unificação de Clientes (mesmo cliente com nomes diferentes por UF)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS clientes_unificados (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                uf TEXT NOT NULL,
                cliente_a TEXT NOT NULL,
                cliente_b TEXT NOT NULL,
                data_criacao TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(uf, cliente_a, cliente_b)
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_clientes_unif_uf ON clientes_unificados(uf)')

        # Tabela de histórico de arquivos importados (MobileLink / Onco+)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS arquivos_importados (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome_arquivo TEXT NOT NULL,
                total_registros INTEGER,
                data_importacao TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cursor.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_arquivos_importados_nome ON arquivos_importados(nome_arquivo)')

        # Tabela de Títulos em Aberto (importada do titulos_vencidos.csv)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS titulos (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                ndoc        TEXT NOT NULL,
                cliente     TEXT,
                nome        TEXT,
                supervisor  TEXT,
                representante TEXT,
                texto       TEXT,
                referencia  TEXT,
                atribuicao  TEXT,
                tipo        TEXT,
                data_doc    TEXT,
                venc_liq    TEXT,
                montante    REAL,
                mont_desc   REAL,
                frm_pgto    TEXT,
                bco_empr    TEXT,
                chv_ref3    TEXT,
                local       TEXT,
                plp         TEXT,
                cnt_cred    TEXT,
                nome_cnt_cred TEXT,
                bandeira    TEXT,
                empresa     TEXT,
                tp_devol    TEXT,
                status      TEXT NOT NULL DEFAULT 'ABERTO',
                data_importacao TEXT,
                data_arquivo    TEXT,
                data_pagamento  TEXT,
                emails_enviados INTEGER DEFAULT 0,
                ultimo_email    TEXT,
                observacao      TEXT,
                UNIQUE(ndoc)
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_titulos_status ON titulos(status)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_titulos_cliente ON titulos(cliente)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_titulos_venc ON titulos(venc_liq)')
        # Migrations: adiciona colunas que podem não existir em bancos antigos
        for _col, _def in [
            ("data_arquivo",  "TEXT"),
            ("consultor",     "TEXT"),
            ("regional",      "TEXT"),
            ("empenho",       "TEXT"),
            ("dias_atraso",   "INTEGER"),
            ("perda",         "REAL"),
            ("inad_mes",      "TEXT"),
            # 04/12/2026: por que o título está PAGO — csv_diario (sumiu do CSV
            # diário), inadimplencia (saiu da planilha mensal) ou manual (botão
            # da tela). Só o manual resiste à volta do título ao CSV; os
            # automáticos são reabertos. Linhas antigas ficam NULL (= automático).
            ("pago_origem",   "TEXT"),
        ]:
            try:
                cursor.execute(f"ALTER TABLE titulos ADD COLUMN {_col} {_def}")
            except Exception:
                pass  # coluna já existe

        # Tabela de controle das importações de inadimplência
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS inadimplencia (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                loja        TEXT,
                cod_sap     TEXT,
                titulo      TEXT,
                cod         TEXT,
                cliente     TEXT,
                uf          TEXT,
                consultor   TEXT,
                regional    TEXT,
                emissao     TEXT,
                vencimento  TEXT,
                valor       REAL,
                df_da       TEXT,
                empenho     TEXT,
                mes         TEXT,
                dias_atraso INTEGER,
                perda       REAL,
                recuperacao REAL,
                data_importacao TEXT
            )
        ''')
        try:
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_inad_codsap ON inadimplencia(cod_sap)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_inad_titulo ON inadimplencia(titulo)')
        except Exception:
            pass

        # Migração: colunas extras da planilha de inadimplência
        for _col, _def in [
            ("perda_julho",       "REAL"),
            ("perda_agosto",      "REAL"),
            ("perda_setembro",    "REAL"),
            ("perda_outubro",     "REAL"),
            ("perda_recuperacao", "REAL"),
        ]:
            try:
                cursor.execute(f"ALTER TABLE inadimplencia ADD COLUMN {_col} {_def}")
            except Exception:
                pass

        # Migração: suporte a múltiplas fontes de planilha de inadimplência
        # (formato antigo "TITULOS" e o extrato mais completo "Export"/PBI)
        # e categoria de Provisão do novo formato. 'ativo' permite "soft
        # delete": a cada importação TODAS as linhas são desativadas (ativo=0)
        # e só as que aparecem no arquivo novo são reativadas — a base é
        # substituída integralmente e as linhas que saíram (quitadas/saíram)
        # ficam como histórico inativo em vez de serem apagadas.
        for _col, _def in [
            ("fonte",    "TEXT"),
            ("provisao", "TEXT"),
            ("ativo",    "INTEGER DEFAULT 1"),
        ]:
            try:
                cursor.execute(f"ALTER TABLE inadimplencia ADD COLUMN {_col} {_def}")
            except Exception:
                pass

        # Migração: baixa propagada do CSV diário de títulos em aberto.
        # Quando um título some da lista diária (foi baixado no SAP) e o
        # vínculo com a linha da inadimplência é inequívoco, a linha é
        # marcada aqui — sem esperar a planilha do mês seguinte.
        #   baixado      1 = já baixado
        #   data_baixa   data em que a baixa foi detectada
        #   baixa_origem de onde veio (csv_diario | manual)
        #   baixa_ndoc   documento do SAP que originou a baixa (auditoria)
        for _col, _def in [
            ("baixado",     "INTEGER DEFAULT 0"),
            ("data_baixa",  "TEXT"),
            ("baixa_origem", "TEXT"),
            ("baixa_ndoc",  "TEXT"),
            # 1 = a linha estava classificada (perda/recuperação) quando foi
            # baixada. A baixa vale, mas fica sinalizada para conferência —
            # tipicamente é uma RECUPERAÇÃO realizada, que merece um olhar.
            ("baixa_conferir", "INTEGER DEFAULT 0"),
        ]:
            try:
                cursor.execute(f"ALTER TABLE inadimplencia ADD COLUMN {_col} {_def}")
            except Exception:
                pass

        # Migração: rastro de baixa revertida na reimportação da planilha
        # mensal. Quando um título que o CSV diário já tinha baixado (via
        # `baixa_ndoc`/`baixa_origem` acima) reaparece na planilha oficial,
        # `importar_inadimplencia` zera `baixado` — o relatório mensal
        # prevalece. Antes disso apagava `baixa_ndoc`/`baixa_origem`/
        # `data_baixa` sem deixar rastro nenhum. Agora guarda aqui pra quem
        # for conferir saber que existiu uma baixa detectada e qual
        # documento/data a originou.
        #   baixa_revertida         1 = a última baixa do CSV diário foi
        #                           desfeita por essa linha ter reaparecido
        #                           na planilha mensal
        #   baixa_revertida_em      data em que a reversão aconteceu
        #   baixa_revertida_ndoc    ndoc que tinha originado a baixa desfeita
        #   baixa_revertida_origem  baixa_origem que tinha originado a baixa desfeita
        for _col, _def in [
            ("baixa_revertida",        "INTEGER DEFAULT 0"),
            ("baixa_revertida_em",     "TEXT"),
            ("baixa_revertida_ndoc",   "TEXT"),
            ("baixa_revertida_origem", "TEXT"),
        ]:
            try:
                cursor.execute(f"ALTER TABLE inadimplencia ADD COLUMN {_col} {_def}")
            except Exception:
                pass

        # Antes de criar o índice único (cod_sap, titulo), remove duplicatas
        # que possam existir de importações anteriores (mantém a de maior id).
        try:
            cursor.execute('''
                DELETE FROM inadimplencia
                WHERE id NOT IN (
                    SELECT MAX(id) FROM inadimplencia
                    WHERE cod_sap IS NOT NULL AND cod_sap != ''
                      AND titulo  IS NOT NULL AND titulo  != ''
                    GROUP BY cod_sap, titulo
                )
                AND cod_sap IS NOT NULL AND cod_sap != ''
                AND titulo  IS NOT NULL AND titulo  != ''
            ''')
            cursor.execute(
                'CREATE UNIQUE INDEX IF NOT EXISTS idx_inad_key ON inadimplencia(cod_sap, titulo)'
            )
        except Exception:
            pass

        # Tabela de observações da inadimplência — persiste reimportações
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS inadimplencia_observacoes (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                cod_sap     TEXT NOT NULL,
                titulo      TEXT NOT NULL,
                observacao  TEXT NOT NULL DEFAULT '',
                criado_em   TEXT,
                atualizado_em TEXT,
                UNIQUE(cod_sap, titulo)
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_inad_obs_codsap ON inadimplencia_observacoes(cod_sap)')

        # Tabela de projeções de perda por mês da inadimplência (EAV).
        # As colunas de perda por mês variam a cada importação (agosto traz
        # SETEMBRO/OUTUBRO; setembro trará OUTUBRO/NOVEMBRO...) — em vez de
        # ALTER TABLE a cada mês novo, guarda-se aqui uma linha por
        # (cod_sap, titulo, mes). 'mes' é o nome interno (ex.: perda_setembro,
        # perda_11_novembro) gerado pelo parser.
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS inadimplencia_perda (
                cod_sap TEXT NOT NULL,
                titulo  TEXT NOT NULL,
                mes     TEXT NOT NULL,
                valor   REAL DEFAULT 0,
                PRIMARY KEY (cod_sap, titulo, mes)
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_inadperda_mes ON inadimplencia_perda(mes)')

        # Tabela de títulos pagos entre importações de inadimplência (EAV).
        # Quando uma importação marca PAGO os títulos que saíram da base
        # (ex.: estavam em julho e não estão mais em agosto), guarda-se uma
        # cópia da linha antiga aqui — alimenta o KPI "Pagos" e o filtro que
        # mostra o que foi pago comparando as duas importações. Substituída
        # a cada importação.
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS inadimplencia_pagos (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                cod_sap     TEXT,
                titulo      TEXT,
                loja        TEXT,
                cod         TEXT,
                cliente     TEXT,
                uf          TEXT,
                consultor   TEXT,
                regional    TEXT,
                emissao     TEXT,
                vencimento  TEXT,
                valor       REAL,
                df_da       TEXT,
                empenho     TEXT,
                mes         TEXT,
                dias_atraso INTEGER,
                perda       REAL,
                recuperacao REAL,
                perda_recuperacao REAL,
                data_pagamento TEXT,
                criado_em   TEXT DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_inadpagos_data ON inadimplencia_pagos(data_pagamento)')

        # Tabela de observações dos títulos em aberto — persiste reimportações
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS titulos_observacoes (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                ndoc        TEXT NOT NULL UNIQUE,
                observacao  TEXT NOT NULL DEFAULT '',
                criado_em   TEXT,
                atualizado_em TEXT
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_titobs_ndoc ON titulos_observacoes(ndoc)')

        # Tabela de metadados da aplicação (chave-valor)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS app_meta (
                chave TEXT PRIMARY KEY,
                valor TEXT
            )
        ''')

        # Tabela de consultores — fonte da verdade para nomes e UFs
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS consultores (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL UNIQUE,
                ufs TEXT NOT NULL,
                clientes TEXT DEFAULT '[]',
                ativo INTEGER DEFAULT 1,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # Migração: popular tabela consultores a partir do config.json se estiver vazia
        try:
            cur_count = cursor.execute("SELECT COUNT(*) FROM consultores").fetchone()[0]
            if cur_count == 0:
                from config import MAPA_CONSULTORES
                for nome, ufs_lista in MAPA_CONSULTORES.items():
                    cursor.execute(
                        "INSERT INTO consultores (nome, ufs) VALUES (?, ?)",
                        (nome, ",".join(ufs_lista))
                    )
                logger.info(f"Tabela consultores populada com {len(MAPA_CONSULTORES)} registros do config.json")
        except Exception as e:
            logger.warning(f"Não foi possível popular tabela consultores: {e}")

        # Migração: adicionar coluna clientes (para consultores com clientes específicos)
        try:
            cursor.execute("SELECT clientes FROM consultores LIMIT 1")
        except Exception:
            try:
                cursor.execute("ALTER TABLE consultores ADD COLUMN clientes TEXT DEFAULT '[]'")
                logger.info("Coluna 'clientes' adicionada à tabela consultores.")
            except Exception as e:
                logger.warning(f"Não foi possível adicionar coluna clientes: {e}")

        # ── Materialized View: Agregação mensal de vendas ─────────────────
        # Pré-agrega vendas por (ano, mês, uf, laboratório, produto, cliente)
        # para que o dashboard consulte centenas de linhas em vez de 100k+.
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS agg_vendas_mensal (
                ano         INTEGER NOT NULL,
                mes         INTEGER NOT NULL,
                uf          TEXT NOT NULL DEFAULT '',
                laboratorio TEXT NOT NULL DEFAULT '',
                produto     TEXT NOT NULL DEFAULT '',
                cliente     TEXT NOT NULL DEFAULT '',
                total_valor REAL DEFAULT 0,
                total_qtd   REAL DEFAULT 0,
                qtd_nfs     INTEGER DEFAULT 0,
                updated_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(ano, mes, uf, laboratorio, produto, cliente)
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_agg_ano_mes ON agg_vendas_mensal(ano, mes)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_agg_uf ON agg_vendas_mensal(uf)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_agg_lab ON agg_vendas_mensal(laboratorio)')

        # ── Materialized View: Agregação de Contratos por UF ──────────────
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS agg_contratos (
                uf             TEXT NOT NULL DEFAULT '',
                laboratorio    TEXT NOT NULL DEFAULT '',
                vigencia_ano   INTEGER DEFAULT 0,
                total_contratos INTEGER DEFAULT 0,
                vl_total       REAL DEFAULT 0,
                faturado_total REAL DEFAULT 0,
                updated_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(uf, laboratorio, vigencia_ano)
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_agg_ctr_uf ON agg_contratos(uf)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_agg_ctr_ano ON agg_contratos(vigencia_ano)')

        # ── Cruzamento PNCP × Contratos ───────────────────────────────────
        # Cada linha é um ITEM de um achado do PNCP ligado a um alvo nosso —
        # a dupla (CNPJ do órgão, princípio ativo) extraída da tabela
        # `contratos`. `status` diz se quem ganhou aquele item foi a nossa
        # empresa ou um concorrente.
        #
        # A versão anterior gravava uma linha por licitação e tinha UNIQUE sem
        # `numero_item`. O SQLite não altera constraint, e como esta tabela é
        # cache regenerável por uma nova varredura, o caminho limpo é recriá-la.
        try:
            antigas = [r[1] for r in cursor.execute("PRAGMA table_info(pncp_cruzamentos)")]
            if antigas and "numero_item" not in antigas:
                logging.getLogger(__name__).info(
                    "pncp_cruzamentos: esquema antigo (sem numero_item) — recriando."
                )
                cursor.execute("DROP TABLE pncp_cruzamentos")
        except Exception as e:
            logging.getLogger(__name__).warning(f"Migração de pncp_cruzamentos ignorada: {e}")

        cursor.execute('''
            CREATE TABLE IF NOT EXISTS pncp_cruzamentos (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                cnpj_orgao        TEXT NOT NULL DEFAULT '',
                principio_ativo   TEXT NOT NULL DEFAULT '',
                orgao_contrato    TEXT DEFAULT '',
                uf_cliente        TEXT DEFAULT '',
                contratos_nossos  TEXT DEFAULT '',
                numero_controle   TEXT NOT NULL DEFAULT '',
                tipo              TEXT DEFAULT '',
                -- T2.6.0b: a ponte para o cache de itens — o número de
                -- controle da contratação no formato cnpj-seq/ano (igual ao
                -- que o cache deveria guardar em numero_controle_pncp).
                -- Preenchida pelo fluxo novo; o cache histórico (1.641
                -- linhas) só recupera via API.
                numero_controle_pncp TEXT DEFAULT '',
                modalidade        TEXT DEFAULT '',
                orgao_pncp        TEXT DEFAULT '',
                unidade           TEXT DEFAULT '',
                uasg              TEXT DEFAULT '',
                uf_pncp           TEXT DEFAULT '',
                municipio         TEXT DEFAULT '',
                objeto            TEXT DEFAULT '',
                descricao_item    TEXT DEFAULT '',
                fornecedor        TEXT DEFAULT '',
                cnpj_fornecedor   TEXT DEFAULT '',
                status            TEXT DEFAULT 'INDEFINIDO',
                -- Sucessão: a partir de quando um achado conta como "contrato
                -- novo". É o fim da nossa vigência (ou o início do contrato,
                -- se ele ainda estiver vigente). `posterior=1` marca o achado
                -- que veio DEPOIS dessa data — o que de fato nos substituiu.
                data_referencia   TEXT DEFAULT '',
                vigencia_nossa    TEXT DEFAULT '',
                posterior         INTEGER DEFAULT 0,
                qtd_solicitada    REAL DEFAULT 0,
                qtd_homologada    REAL DEFAULT 0,
                preco_unitario    REAL DEFAULT 0,
                preco_homologado  REAL DEFAULT 0,
                valor_homologado  REAL DEFAULT 0,
                valor_estimado    REAL DEFAULT 0,
                situacao          TEXT DEFAULT '',
                data_publicacao   TEXT DEFAULT '',
                fim_vigencia      TEXT DEFAULT '',
                link              TEXT DEFAULT '',
                -- Granularidade é o ITEM da licitação, não a licitação: num
                -- mesmo edital de MESALAZINA cada dosagem foi para um
                -- fornecedor diferente. dose_mg/forma vêm do parser de
                -- apresentação e são o que liga o item ao nosso contrato.
                numero_item       TEXT DEFAULT '',
                dose_mg           REAL,
                forma             TEXT DEFAULT '',
                prolongada        INTEGER DEFAULT 0,
                contratacao_origem TEXT DEFAULT '',
                -- Monitor de novidades: `primeira_vez_em` é preservado entre
                -- varreduras (nunca sobrescrito no upsert), e `visto=0` marca
                -- o que apareceu DEPOIS de o alvo já ter sido varrido antes.
                -- Na primeira varredura de um alvo tudo entra com visto=1,
                -- senão a linha de base viraria centenas de falsos alertas.
                -- Janela de propostas. Enquanto `data_encerramento_proposta`
                -- for futura, a disputa está ABERTA — é oportunidade, não
                -- derrota, e ganha o olho azul.
                abertura_proposta     TEXT DEFAULT '',
                encerramento_proposta TEXT DEFAULT '',
                primeira_vez_em   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                visto             INTEGER DEFAULT 1,
                -- T4.2: faixa do matcher da §2.5 ('atual' | 'nova' |
                -- 'relacionada'). '' = linha antiga / registro sem
                -- classificação (sem_itens).
                faixa             TEXT DEFAULT '',
                -- ADICIONADO em 09/11/2026: situação do ITEM no PNCP
                -- ("Fracassado", "Deserto", "Em andamento"...). Separa
                -- "ninguém venceu" (SEM_VENCEDOR) de "vencedor ainda não
                -- divulgado" (INDEFINIDO) — medido: 44% dos INDEFINIDO
                -- eram fracassado/deserto/anulado.
                situacao_item     TEXT DEFAULT '',
                data_varredura    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(cnpj_orgao, principio_ativo, numero_controle, numero_item)
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_pncp_cnpj ON pncp_cruzamentos(cnpj_orgao)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_pncp_pa ON pncp_cruzamentos(principio_ativo)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_pncp_chave ON pncp_cruzamentos(cnpj_orgao, principio_ativo)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_pncp_status ON pncp_cruzamentos(status)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_pncp_uf ON pncp_cruzamentos(uf_cliente)')

        # ── Cursor da varredura rotativa ─────────────────────────────────
        # Quando cada alvo (CNPJ × princípio ativo) foi varrido pela última
        # vez. É o que o rodízio de `listar_alvos(ordem="rodizio")` usa para
        # escalonar a carteira inteira. Tabela PRÓPRIA de propósito: os
        # cruzamentos podem ser limpos pela tela de manutenção, e o histórico
        # de varredura não deve sumir junto — senão o rodízio recomeçaria do
        # zero e os alvos mais valiosos seriam varridos de novo antes dos que
        # nunca entraram.
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS pncp_cursor_varredura (
                cnpj_orgao        TEXT NOT NULL DEFAULT '',
                principio_ativo   TEXT NOT NULL DEFAULT '',
                ultima_varredura  TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (cnpj_orgao, principio_ativo)
            )
        ''')

        # ── Cache persistente de itens (T2.1) ─────────────────────────────
        # A lista de produtos de cada contratação era baixada repetidamente
        # (um edital que interessa a 7 moléculas do mesmo órgão = 7 downloads).
        # A CHAVE CANÔNICA é "{cnpj dígito puro}-{ano}-{seq}" — NUNCA o nº de
        # controle nem CNPJ mascarado (B2/B9): é a única forma derivada do que
        # toda chamada a listar_itens já recebe na assinatura; numero_controle
        # não está disponível em todos os caminhos. `numero_controle_pncp` é
        # só coluna informativa.
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS pncp_itens_cache (
                chave                 TEXT PRIMARY KEY,
                itens                 TEXT NOT NULL DEFAULT '[]',
                coletado_em           TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                encerramento_proposta TEXT DEFAULT '',
                numero_controle_pncp  TEXT DEFAULT '',
                atualizado_em         TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # Migração (T2.5.2): marcação de suspeita de truncagem. Nunca DELETE
        # (R6) — o dado sai de uso por regra, não some: linha marcada deixa
        # de ser tratada como imutável até ser recoletada com sucesso.
        try:
            cursor.execute("ALTER TABLE pncp_itens_cache "
                           "ADD COLUMN suspeita_truncagem INTEGER DEFAULT 0")
        except Exception:
            pass  # coluna já existe

        # Migração para bancos criados antes das colunas de sucessão / UASG.
        for coluna, tipo in (("data_referencia", "TEXT DEFAULT ''"),
                             ("vigencia_nossa", "TEXT DEFAULT ''"),
                             ("posterior", "INTEGER DEFAULT 0"),
                             ("uasg", "TEXT DEFAULT ''"),
                             ("numero_item", "TEXT DEFAULT ''"),
                             ("dose_mg", "REAL"),
                             ("forma", "TEXT DEFAULT ''"),
                             ("prolongada", "INTEGER DEFAULT 0"),
                             ("contratacao_origem", "TEXT DEFAULT ''"),
                             # Sem DEFAULT explícito, o ALTER deixa NULL tanto
                             # nas linhas antigas quanto nas novas — e o filtro
                             # "novidades dos últimos N dias" nunca acha nada.
                             ("primeira_vez_em", "TIMESTAMP DEFAULT CURRENT_TIMESTAMP"),
                             ("visto", "INTEGER DEFAULT 1"),
                             ("abertura_proposta", "TEXT DEFAULT ''"),
                             ("encerramento_proposta", "TEXT DEFAULT ''"),
                             ("numero_controle_pncp", "TEXT DEFAULT ''"),
                             # T4.2: faixa do matcher da §2.5 ('atual' | 'nova'
                             # | 'relacionada'). '' = linha antiga ou registro
                             # sem classificação (sem_itens) — nunca 'atual'
                             # forçado, para não mentir sobre o passado.
                             ("faixa", "TEXT DEFAULT ''"),
                             # 09/11/2026: situação do item (SEM_VENCEDOR).
                             ("situacao_item", "TEXT DEFAULT ''")):
            try:
                cursor.execute(f"ALTER TABLE pncp_cruzamentos ADD COLUMN {coluna} {tipo}")
            except Exception:
                pass  # coluna já existe
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_pncp_uasg ON pncp_cruzamentos(uasg)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_pncp_visto ON pncp_cruzamentos(visto)')
        # Linhas gravadas enquanto a coluna não tinha default ficaram sem data.
        # A varredura é a melhor aproximação de quando o achado surgiu.
        try:
            cursor.execute("UPDATE pncp_cruzamentos SET primeira_vez_em = data_varredura "
                           "WHERE primeira_vez_em IS NULL AND data_varredura IS NOT NULL")
        except Exception:
            pass

        # ── UASG → órgão ──────────────────────────────────────────────────
        # A base de contratos identifica o cliente por CNPJ e nome; a UASG só
        # existe no PNCP. Esta tabela guarda a tradução para que uma busca por
        # UASG não precise bater na API toda vez.
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS pncp_uasg (
                uasg          TEXT PRIMARY KEY,
                cnpj          TEXT DEFAULT '',
                orgao         TEXT DEFAULT '',
                unidade       TEXT DEFAULT '',
                uf            TEXT DEFAULT '',
                atualizado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_uasg_cnpj ON pncp_uasg(cnpj)')

        # ── REME: relação de medicamentos e responsabilidade de aquisição ──
        # Uma linha por apresentação (a mesma DCB pode ter faixas diferentes
        # por dose/forma — RITUXIMABE é 1A em 10mg/mL e SES em 50mg/mL).
        # `dcb_base` é a molécula sem o sal ('Acetato de desmopressina' →
        # 'DESMOPRESSINA'), que é o que casa com o nosso principio_ativo.
        # A UNIQUE mudou ao entrar a RENAME; como é tabela de referência
        # reimportável, recriar é mais simples e seguro que migrar. Precisa
        # rodar ANTES do CREATE, senão o IF NOT EXISTS não recria nada.
        try:
            cols_reme = [r[1] for r in cursor.execute("PRAGMA table_info(reme_itens)")]
            if cols_reme and "componente" not in cols_reme:
                logging.getLogger(__name__).info(
                    "reme_itens: esquema antigo — recriando para acomodar a RENAME.")
                cursor.execute("DROP TABLE reme_itens")
        except Exception:
            pass

        cursor.execute('''
            CREATE TABLE IF NOT EXISTS reme_itens (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                dcb            TEXT NOT NULL DEFAULT '',
                dcb_base       TEXT NOT NULL DEFAULT '',
                concentracao   TEXT DEFAULT '',
                forma          TEXT DEFAULT '',
                dose_mg        REAL,
                forma_norm     TEXT DEFAULT '',
                prolongada     INTEGER DEFAULT 0,
                aquisicao      TEXT DEFAULT '',
                financiamento  TEXT DEFAULT '',
                documento      TEXT DEFAULT '',
                -- Campos da RENAME (base nacional). O componente diz o bloco de
                -- financiamento (Básico/Especializado/Estratégico/Oncológico) e
                -- `oncologia` distingue compra centralizada pelo MS de
                -- descentralizada (hospital compra e é ressarcido por APAC) —
                -- é o que diz se existe venda para nós.
                componente     TEXT DEFAULT '',
                oncologia      TEXT DEFAULT '',
                atc            TEXT DEFAULT '',
                aware          TEXT DEFAULT '',
                comprador      TEXT DEFAULT '',
                -- Menor número vence quando duas listas divergem.
                prioridade     INTEGER DEFAULT 9,
                fonte          TEXT DEFAULT '',
                importado_em   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(fonte, dcb, concentracao, forma, aquisicao, componente)
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_reme_base ON reme_itens(dcb_base)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_reme_aq ON reme_itens(aquisicao)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_reme_prio ON reme_itens(prioridade)')

        # ── Órgãos sob vigilância permanente ──────────────────────────────
        # Nestes CNPJs as moléculas da REME são buscadas no PNCP mesmo sem
        # contrato nosso — é a lista de oportunidades a monitorar.
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS pncp_vigilancia (
                cnpj         TEXT PRIMARY KEY,
                orgao        TEXT DEFAULT '',
                uf           TEXT DEFAULT '',
                ativo        INTEGER DEFAULT 1,
                observacao   TEXT DEFAULT '',
                criado_em    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_vigilancia_uf ON pncp_vigilancia(uf)')

        # ── Plano de Contratações Anual (PCA) ─────────────────────────────
        # O que cada órgão PLANEJA comprar no ano, publicado antes de existir
        # edital. É a única fonte com antecedência de meses — o resto do
        # sistema só enxerga depois que a licitação saiu.
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS pncp_pca (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                cnpj_orgao        TEXT NOT NULL DEFAULT '',
                orgao             TEXT DEFAULT '',
                uf                TEXT DEFAULT '',
                ano               INTEGER,
                sequencial        TEXT DEFAULT '',
                numero_item       TEXT DEFAULT '',
                descricao         TEXT DEFAULT '',
                -- Casamento com a nossa carteira: princípio ativo achado na
                -- descrição, mais dose/forma pelo parser de apresentação.
                principio_ativo   TEXT DEFAULT '',
                dose_mg           REAL,
                forma             TEXT DEFAULT '',
                unidade_fornecimento TEXT DEFAULT '',
                quantidade        REAL DEFAULT 0,
                valor_unitario    REAL DEFAULT 0,
                valor_total       REAL DEFAULT 0,
                data_desejada     TEXT DEFAULT '',
                unidade_requisitante TEXT DEFAULT '',
                grupo             TEXT DEFAULT '',
                classificacao     TEXT DEFAULT '',
                data_importacao   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(cnpj_orgao, ano, sequencial, numero_item)
            )
        ''')
        # ── Oportunidades: disputas ABERTAS em âmbito nacional ────────────
        # Tabela separada de `pncp_cruzamentos` de propósito. Aquela responde
        # "quem me sucedeu nos meus clientes" e depende de termos contrato no
        # CNPJ; esta responde "onde há disputa aberta desta molécula, em
        # qualquer órgão do país". Misturar as duas quebraria a regra de
        # sucessão e o cálculo do olho.
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS pncp_oportunidades (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                numero_controle   TEXT NOT NULL DEFAULT '',
                principio_ativo   TEXT NOT NULL DEFAULT '',
                titulo            TEXT DEFAULT '',
                objeto            TEXT DEFAULT '',
                cnpj_orgao        TEXT DEFAULT '',
                orgao             TEXT DEFAULT '',
                unidade           TEXT DEFAULT '',
                uasg              TEXT DEFAULT '',
                uf                TEXT DEFAULT '',
                municipio         TEXT DEFAULT '',
                modalidade        TEXT DEFAULT '',
                situacao          TEXT DEFAULT '',
                abertura_proposta TEXT DEFAULT '',
                encerramento_proposta TEXT DEFAULT '',
                data_publicacao   TEXT DEFAULT '',
                valor_estimado    REAL DEFAULT 0,
                link              TEXT DEFAULT '',
                -- Contexto comercial: já somos fornecedores deste órgão?
                -- E já fornecemos esta molécula aqui?
                ja_cliente        INTEGER DEFAULT 0,
                ja_fornecemos     INTEGER DEFAULT 0,
                descricao_item    TEXT DEFAULT '',
                -- De onde veio a confirmação da molécula (04/09/2026, D1):
                -- "item" | "objeto" | "sem_leitura" (vazio = rodada sem
                -- conferência). Ver confirmar_moleculas_nos_itens.
                confirmado_por    TEXT DEFAULT '',
                primeira_vez_em   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                visto             INTEGER DEFAULT 0,
                data_varredura    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(numero_controle, principio_ativo)
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_op_prazo ON pncp_oportunidades(encerramento_proposta)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_op_pa ON pncp_oportunidades(principio_ativo)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_op_uf ON pncp_oportunidades(uf)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_op_visto ON pncp_oportunidades(visto)')

        # ── Prospecção: quem compra a molécula, nas UFs escolhidas ────────
        #
        # Terceira tabela do PNCP, e de propósito.
        #
        #   pncp_cruzamentos  — parte dos NOSSOS contratos e responde "quem me
        #                       sucedeu neste CNPJ". Alimenta o olho.
        #   pncp_oportunidades— parte da molécula e varre o país, mas só o que
        #                       está com proposta ABERTA.
        #   pncp_prospeccao   — parte da molécula dentro de UFs escolhidas, sem
        #                       exigir contrato nosso e sem exigir disputa
        #                       aberta. Responde "quem compra isso aqui".
        #
        # Misturar qualquer uma na outra quebraria o cálculo das duas primeiras:
        # a de cruzamentos precisa de data de referência e contrato nosso; a de
        # oportunidades pressupõe prazo em aberto. Aqui não há nenhum dos dois.
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS pncp_prospeccao (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                numero_controle   TEXT NOT NULL DEFAULT '',
                principio_ativo   TEXT NOT NULL DEFAULT '',
                tipo              TEXT DEFAULT '',
                titulo            TEXT DEFAULT '',
                objeto            TEXT DEFAULT '',
                descricao_item    TEXT DEFAULT '',
                cnpj_orgao        TEXT DEFAULT '',
                orgao             TEXT DEFAULT '',
                unidade           TEXT DEFAULT '',
                uasg              TEXT DEFAULT '',
                uf                TEXT DEFAULT '',
                municipio         TEXT DEFAULT '',
                modalidade        TEXT DEFAULT '',
                situacao          TEXT DEFAULT '',
                fornecedor        TEXT DEFAULT '',
                cnpj_fornecedor   TEXT DEFAULT '',
                status            TEXT DEFAULT '',
                quantidade        REAL DEFAULT 0,
                preco_unitario    REAL DEFAULT 0,
                valor_total       REAL DEFAULT 0,
                data_publicacao   TEXT DEFAULT '',
                fim_vigencia      TEXT DEFAULT '',
                encerramento_proposta TEXT DEFAULT '',
                link              TEXT DEFAULT '',
                -- Contexto comercial, para separar mercado novo de carteira.
                ja_cliente        INTEGER DEFAULT 0,
                ja_fornecemos     INTEGER DEFAULT 0,
                -- De onde veio a confirmação da molécula (04/09/2026, D1):
                -- "item" | "objeto" | "sem_leitura" (vazio = rodada sem
                -- conferência). Ver confirmar_moleculas_nos_itens.
                confirmado_por    TEXT DEFAULT '',
                primeira_vez_em   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                visto             INTEGER DEFAULT 0,
                data_varredura    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(numero_controle, principio_ativo, cnpj_orgao)
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_prosp_pa ON pncp_prospeccao(principio_ativo)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_prosp_uf ON pncp_prospeccao(uf)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_prosp_cnpj ON pncp_prospeccao(cnpj_orgao)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_prosp_cliente ON pncp_prospeccao(ja_cliente)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_prosp_pub ON pncp_prospeccao(data_publicacao)')

        # Migração: liga cada Empenho/Contrato ao edital/compra que o originou
        # (numeroControlePncpCompra do PNCP). Sem isso não dá para agrupar
        # "CONTRATO + seus EMPENHOS" no relatório de saldo de ata.
        #
        # `inicio_vigencia` acompanha `fim_vigencia` (já existia, mas nunca
        # tinha par de início) — juntos formam o período de vigência de um
        # Contrato/Empenho nos relatórios de Prospecção.
        #
        # `confirmado_por` (04/09/2026, D1): de onde veio a confirmação da
        # molécula na conferência — "item" | "objeto" | "sem_leitura".
        for coluna, tipo in (("contratacao_origem", "TEXT DEFAULT ''"),
                             ("inicio_vigencia", "TEXT DEFAULT ''"),
                             ("confirmado_por", "TEXT DEFAULT ''")):
            try:
                cursor.execute(f"ALTER TABLE pncp_prospeccao ADD COLUMN {coluna} {tipo}")
            except Exception:
                pass  # coluna já existe
        # A mesma coluna, para a tabela de Oportunidades (varredura de
        # disputas abertas, que também passa pela conferência).
        for coluna, tipo in (("confirmado_por", "TEXT DEFAULT ''"),):
            try:
                cursor.execute(f"ALTER TABLE pncp_oportunidades ADD COLUMN {coluna} {tipo}")
            except Exception:
                pass  # coluna já existe

        # ── CAPAG: Capacidade de Pagamento (Tesouro Nacional) ──────────────
        # Nota de risco fiscal (A/B/C/D) de cada município e estado, usada na
        # Prospecção para sinalizar a saúde financeira do comprador. Não vem
        # de uma API: é importada periodicamente de uma planilha do Tesouro
        # (ver services/capag_service.py) e cacheada aqui — a tela nunca
        # baixa nada, só lê estas duas tabelas.
        # `municipio_norm` é a chave de casamento (maiúsculo, sem acento),
        # igual ao padrão usado em `_norm` por todo o resto do sistema.
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS capag_municipios (
                uf              TEXT NOT NULL DEFAULT '',
                municipio       TEXT NOT NULL DEFAULT '',
                municipio_norm  TEXT NOT NULL DEFAULT '',
                nota            TEXT DEFAULT '',
                indicador1      TEXT DEFAULT '',
                indicador2      TEXT DEFAULT '',
                indicador3      TEXT DEFAULT '',
                referencia      TEXT DEFAULT '',
                atualizado_em   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (uf, municipio_norm)
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_capag_mun_uf ON capag_municipios(uf)')

        cursor.execute('''
            CREATE TABLE IF NOT EXISTS capag_estados (
                uf              TEXT PRIMARY KEY,
                nota            TEXT DEFAULT '',
                indicador1      TEXT DEFAULT '',
                indicador2      TEXT DEFAULT '',
                indicador3      TEXT DEFAULT '',
                referencia      TEXT DEFAULT '',
                atualizado_em   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # ── Produtos prioritários ─────────────────────────────────────────
        # O catálogo do que a empresa de fato trabalha. É a lista que dirige a
        # varredura diária de oportunidades: sem ela, a busca sai dos contratos
        # e nunca alcança produto que ainda não vendemos em lugar nenhum.
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS produtos_prioritarios (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                status          TEXT DEFAULT 'Ativo',
                nome            TEXT DEFAULT '',
                descricao       TEXT DEFAULT '',
                laboratorio     TEXT DEFAULT '',
                principio_ativo TEXT NOT NULL DEFAULT '',
                -- Molécula sem sal: é por ela que se busca no PNCP, já que o
                -- edital raramente repete a grafia da nossa planilha.
                molecula        TEXT NOT NULL DEFAULT '',
                marca           TEXT DEFAULT '',
                apresentacao    TEXT DEFAULT '',
                dose_mg         REAL,
                forma           TEXT DEFAULT '',
                -- Desligar aqui tira a molécula da varredura sem apagar o item.
                monitorar       INTEGER DEFAULT 1,
                importado_em    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(nome, apresentacao)
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_prio_mol ON produtos_prioritarios(molecula)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_prio_status ON produtos_prioritarios(status)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_prio_mon ON produtos_prioritarios(monitorar)')

        cursor.execute('CREATE INDEX IF NOT EXISTS idx_pca_cnpj ON pncp_pca(cnpj_orgao)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_pca_pa ON pncp_pca(principio_ativo)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_pca_ano ON pncp_pca(ano)')

        # ── CATMAT: catálogo de materiais do Compras.gov.br (Onda 3, T3.1) ─
        # Espelho LOCAL da classe 6505 ("Drogas e medicamentos") do catálogo
        # federal. Dado de APOIO: não é fonte de contratação e não muda o eixo
        # da busca (R3 da Onda 3) — a /api/search/ do PNCP continua sendo a
        # fonte. O que o CATMAT oferece é o `nomePdm`, o princípio ativo
        # canônico do governo, candidato a fonte de sinônimos da §2.5.
        #
        # Contrato validado ao vivo em 02/09/2026 contra
        # https://dadosabertos.compras.gov.br:
        #   · 12.372 itens e 1.892 PDMs na classe 6505 (a literatura dizia
        #     5.788/1.430 — desatualizada); a contagem OSCILA entre chamadas
        #     (12.372 e 12.359 com segundos de diferença).
        #   · statusItem=true devolve 6.736 dos 12.372; statusPdm=true, 1.582
        #     dos 1.892. Guardamos ATIVOS E INATIVOS: o item inativo ainda
        #     aparece em edital antigo, e é entre os inativos que mora o lixo
        #     do catálogo (BEZAFIBRATO INATIVO TEM OUTRO) que a medição de
        #     cobertura precisa CONTAR antes de calcular qualquer percentual.
        #
        # AUSÊNCIA É MARCADA, NUNCA APAGADA (R11 + regra do silêncio da
        # fonte). `visto_em` recebe o instante de toda carga que ENXERGOU a
        # linha; `ausente_em` só é preenchido por uma carga ÍNTEGRA — que
        # varreu a classe inteira, sem `--limite` e sem filtro de status, e
        # sem truncar. Carga parcial não tem opinião sobre o que não olhou, e
        # portanto não marca nada. Item que reaparece tem `ausente_em`
        # zerado. Nenhum caminho desta tabela executa DELETE.
        # ADICIONADO em 10/11/2026 (Tarefa B1): catmat_itens e catmat_pdm foram
        # substituídas por dp_catalogo_item e dp_catalogo_pdm (services/dados_publicos/catalogo.py).
        # Os comentários históricos acima ficam preservados como registro da medição de 02/09/2026.
        cursor.execute('DROP TABLE IF EXISTS catmat_itens')
        cursor.execute('DROP TABLE IF EXISTS catmat_pdm')

        try:
            conn.commit()
        finally:
            conn.close()

    def get_meta(self, chave: str, default=None):
        """Lê um valor genérico da tabela app_meta."""
        try:
            conn = self.get_connection()
            cur = conn.execute("SELECT valor FROM app_meta WHERE chave=?", (chave,))
            row = cur.fetchone()
            conn.close()
            return row[0] if row else default
        except Exception:
            return default

    def set_meta(self, chave: str, valor: str):
        """Grava (ou atualiza) um valor genérico na tabela app_meta."""
        try:
            conn = self.get_connection()
            conn.execute(
                "INSERT INTO app_meta(chave, valor) VALUES(?,?) "
                "ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
                (chave, valor),
            )
            conn.commit()
            conn.close()
        except Exception:
            pass

    # ── Materialized View: Agregação Mensal de Vendas ─────────────

    def reagregar_vendas(self) -> dict:
        """Reconstrói a tabela agg_vendas_mensal a partir dos dados brutos de vendas.
        Esta materialized view reduz consultas do dashboard de 100k+ linhas para centenas.
        """
        try:
            with self._write_lock:
                conn = self.get_connection()
                try:
                    cursor = conn.cursor()
                    cursor.execute("DELETE FROM agg_vendas_mensal")
                    cursor.execute("""
                        INSERT INTO agg_vendas_mensal (ano, mes, uf, laboratorio, produto, cliente, total_valor, total_qtd, qtd_nfs)
                        SELECT
                            CAST(strftime('%Y', data_emissao) AS INTEGER) AS ano,
                            CAST(strftime('%m', data_emissao) AS INTEGER) AS mes,
                            COALESCE(uf, '') AS uf,
                            COALESCE(laboratorio, '') AS laboratorio,
                            COALESCE(produto, '') AS produto,
                            COALESCE(cliente, '') AS cliente,
                            SUM(COALESCE(valor_total, 0)) AS total_valor,
                            SUM(COALESCE(quantidade, 0)) AS total_qtd,
                            COUNT(DISTINCT numero_nf) AS qtd_nfs
                        FROM vendas
                        WHERE data_emissao IS NOT NULL
                        GROUP BY ano, mes, uf, laboratorio, produto, cliente
                    """)
                    conn.commit()
                    total = cursor.execute("SELECT COUNT(*) FROM agg_vendas_mensal").fetchone()[0]
                    return {"ok": True, "total": total, "mensagem": f"Agregado reconstruído com {total} linhas."}
                finally:
                    conn.close()
        except Exception as e:
            logger.error(f"Erro ao reagregar vendas: {e}")
            return {"ok": False, "mensagem": str(e)}

    def carregar_agg_vendas(self, filtros: dict = None):
        """Carrega dados da materialized view agg_vendas_mensal com filtros opcionais.
        Muito mais rápido que carregar vendas brutas (centenas vs 100k+ linhas).
        """
        conn = self.get_read_connection()
        try:
            query = "SELECT * FROM agg_vendas_mensal WHERE 1=1"
            params = []
            if filtros:
                if filtros.get('uf'):
                    ufs = [u.strip() for u in filtros['uf'].split(';') if u.strip()]
                    if ufs:
                        placeholders = ','.join(['?'] * len(ufs))
                        query += f" AND uf IN ({placeholders})"
                        params.extend(ufs)
                if filtros.get('laboratorio'):
                    query += " AND laboratorio LIKE ?"
                    params.append(f"%{filtros['laboratorio']}%")
                if filtros.get('produto'):
                    query += " AND produto LIKE ?"
                    params.append(f"%{filtros['produto']}%")
                if filtros.get('cliente'):
                    query += " AND cliente LIKE ?"
                    params.append(f"%{filtros['cliente']}%")
                if filtros.get('ano'):
                    query += " AND ano = ?"
                    params.append(int(filtros['ano']))
                if filtros.get('ano_min'):
                    query += " AND ano >= ?"
                    params.append(int(filtros['ano_min']))
                if filtros.get('ano_max'):
                    query += " AND ano <= ?"
                    params.append(int(filtros['ano_max']))
                if filtros.get('mes'):
                    query += " AND mes = ?"
                    params.append(int(filtros['mes']))
            df = pd.read_sql_query(query, conn, params=params)
            return df
        except Exception as e:
            logger.error(f"Erro ao carregar agg_vendas: {e}")
            return pd.DataFrame()

    # ── Materialized View: Agregação de Contratos ─────────────────

    def reagregar_contratos(self) -> dict:
        """Reconstrói agg_contratos — agrega contratos por UF/laboratório/ano."""
        try:
            with self._write_lock:
                conn = self.get_connection()
                try:
                    cursor = conn.cursor()
                    cursor.execute("DELETE FROM agg_contratos")
                    cursor.execute("""
                        INSERT INTO agg_contratos (uf, laboratorio, vigencia_ano, total_contratos, vl_total, faturado_total)
                        SELECT
                            COALESCE(uf_cliente, '') AS uf,
                            COALESCE(laboratorio, '') AS laboratorio,
                            CAST(COALESCE(CAST(strftime('%Y', vigencia) AS INTEGER), 0) AS INTEGER) AS vigencia_ano,
                            COUNT(*) AS total_contratos,
                            SUM(COALESCE(vl_total, 0)) AS vl_total,
                            SUM(COALESCE(faturado, 0)) AS faturado_total
                        FROM contratos
                        GROUP BY uf, laboratorio, vigencia_ano
                    """)
                    conn.commit()
                    total = cursor.execute("SELECT COUNT(*) FROM agg_contratos").fetchone()[0]
                    return {"ok": True, "total": total, "mensagem": f"Agg contratos reconstruído: {total} linhas."}
                finally:
                    conn.close()
        except Exception as e:
            logger.error(f"Erro ao reagregar contratos: {e}")
            return {"ok": False, "mensagem": str(e)}

    def carregar_agg_contratos(self, uf: str = None, vigencia_ano: int = None,
                               ufs_permitidas: list | None = None):
        """Carrega agg_contratos com filtros opcionais.

        `ufs_permitidas` (06/10/2026, PLANO_ESCALA_100 etapa 4): o escopo do
        usuário vai para o WHERE — o consultor recebe só as linhas das UFs
        dele, em vez de a tabela inteira ser lida e filtrada no pandas.
        None = sem restrição (admin); lista vazia = nenhuma linha.
        """
        conn = self.get_read_connection()
        try:
            query = "SELECT * FROM agg_contratos WHERE 1=1"
            params = []
            if ufs_permitidas is not None:
                ufs_ok = [str(u).strip().upper() for u in ufs_permitidas if str(u).strip()]
                if not ufs_ok:
                    query += " AND 1=0"
                else:
                    query += f" AND UPPER(TRIM(uf)) IN ({','.join('?' * len(ufs_ok))})"
                    params.extend(ufs_ok)
            if uf:
                query += " AND uf = ?"
                params.append(uf.strip().upper())
            if vigencia_ano:
                query += " AND vigencia_ano = ?"
                params.append(int(vigencia_ano))
            return pd.read_sql_query(query, conn, params=params)
        except Exception as e:
            logger.error(f"Erro ao carregar agg_contratos: {e}")
            return pd.DataFrame()

    # ── Consultores ──────────────────────────────────────────────

    def listar_consultores(self) -> list[dict]:
        """Retorna todos os consultores ativos da tabela consultores com UFs e clientes."""
        try:
            conn = self.get_connection()
            cur = conn.execute(
                "SELECT nome, ufs, clientes, ativo FROM consultores ORDER BY nome"
            )
            rows = cur.fetchall()
            conn.close()
            resultado = []
            for r in rows:
                ufs = r[1].split(",") if r[1] else []
                # Filtra strings vazias que podem vir de split
                ufs = [u for u in ufs if u.strip()]
                clientes_raw = r[2] if len(r) > 2 else '[]'
                try:
                    import json
                    clientes = json.loads(clientes_raw) if clientes_raw else []
                except (json.JSONDecodeError, TypeError):
                    clientes = []
                resultado.append({
                    "nome": r[0],
                    "ufs": ufs,
                    "clientes": clientes,
                    "ativo": bool(r[3])
                })
            return resultado
        except Exception as e:
            logger.error(f"Erro ao listar consultores: {e}")
            return []

    def criar_consultor(self, nome: str, ufs: list[str] | None = None,
                        clientes: list[str] | None = None) -> dict:
        """Cria um novo consultor na tabela consultores."""
        conn = self.get_connection()
        try:
            nome_up = nome.upper().strip()
            if not nome_up:
                return {"ok": False, "mensagem": "Nome do consultor é obrigatório"}
            cur = conn.execute("SELECT id FROM consultores WHERE nome=?", (nome_up,))
            if cur.fetchone():
                return {"ok": False, "mensagem": f"Já existe um consultor com nome '{nome_up}'"}
            ufs_str = ",".join(ufs) if ufs else ""
            import json
            clientes_str = json.dumps(clientes or [])
            conn.execute(
                "INSERT INTO consultores (nome, ufs, clientes) VALUES (?, ?, ?)",
                (nome_up, ufs_str, clientes_str)
            )
            conn.commit()
            return {"ok": True, "mensagem": f"Consultor '{nome_up}' criado com sucesso"}
        except Exception as e:
            conn.rollback()
            return {"ok": False, "mensagem": str(e)}
        finally:
            conn.close()

    def atualizar_consultor(self, nome: str, ufs: list[str] | None = None,
                            clientes: list[str] | None = None) -> dict:
        """Atualiza UFs e/ou clientes de um consultor existente."""
        conn = self.get_connection()
        try:
            nome_up = nome.upper().strip()
            cur = conn.execute("SELECT id FROM consultores WHERE nome=?", (nome_up,))
            if not cur.fetchone():
                return {"ok": False, "mensagem": f"Consultor '{nome_up}' não encontrado"}
            import json
            updates = []
            params = []
            if ufs is not None:
                updates.append("ufs = ?")
                params.append(",".join(ufs))
            if clientes is not None:
                updates.append("clientes = ?")
                params.append(json.dumps(clientes))
            if not updates:
                return {"ok": False, "mensagem": "Nenhum campo para atualizar"}
            updates.append("updated_at = CURRENT_TIMESTAMP")
            params.append(nome_up)
            conn.execute(f"UPDATE consultores SET {', '.join(updates)} WHERE nome=?", params)
            conn.commit()
            return {"ok": True, "mensagem": f"Consultor '{nome_up}' atualizado com sucesso"}
        except Exception as e:
            conn.rollback()
            return {"ok": False, "mensagem": str(e)}
        finally:
            conn.close()

    def excluir_consultor(self, nome: str) -> dict:
        """Exclui um consultor da tabela consultores."""
        conn = self.get_connection()
        try:
            nome_up = nome.upper().strip()
            cur = conn.execute("SELECT id FROM consultores WHERE nome=?", (nome_up,))
            if not cur.fetchone():
                return {"ok": False, "mensagem": f"Consultor '{nome_up}' não encontrado"}
            conn.execute("DELETE FROM consultores WHERE nome=?", (nome_up,))
            conn.commit()
            return {"ok": True, "mensagem": f"Consultor '{nome_up}' excluído com sucesso"}
        except Exception as e:
            conn.rollback()
            return {"ok": False, "mensagem": str(e)}
        finally:
            conn.close()

    def renomear_consultor_db(self, nome_antigo: str, nome_novo: str) -> dict:
        """
        Renomeia um consultor na tabela consultores.
        Retorna dict com 'ok' e 'mensagem'.
        """
        conn = self.get_connection()
        try:
            cur = conn.execute("SELECT id FROM consultores WHERE nome=?", (nome_antigo,))
            if not cur.fetchone():
                return {"ok": False, "mensagem": f"Consultor '{nome_antigo}' não encontrado"}

            cur = conn.execute("SELECT id FROM consultores WHERE nome=?", (nome_novo,))
            if cur.fetchone():
                return {"ok": False, "mensagem": f"Já existe um consultor com nome '{nome_novo}'"}

            conn.execute(
                "UPDATE consultores SET nome=?, updated_at=CURRENT_TIMESTAMP WHERE nome=?",
                (nome_novo, nome_antigo)
            )
            conn.commit()
            return {"ok": True, "mensagem": f"Consultor renomeado de '{nome_antigo}' para '{nome_novo}'"}
        except Exception as e:
            conn.rollback()
            return {"ok": False, "mensagem": str(e)}
        finally:
            conn.close()

    def clientes_disponiveis(self) -> list[str]:
        """Retorna lista de todos os clientes/órgãos distintos de contratos, vendas e reservas."""
        clientes_set = set()
        try:
            conn = self.get_read_connection()
            # Contratos — a coluna que guarda o órgão mudou de nome ao longo das
            # versões da planilha, então tenta as variantes conhecidas.
            #
            # ATENÇÃO (corrigido em 30/07/2026): antes o try/except envolvia o
            # for INTEIRO. Como 'ORGÃO' não existe no schema atual, a segunda
            # iteração levantava OperationalError e abortava o laço todo —
            # 'CLIENTE' e 'ORGAO_CLIENTE' nunca eram consultadas. Agora o
            # try/except é por coluna, então uma variante inexistente é apenas
            # ignorada. ('ORGAO' também estava duplicado na tupla.)
            #
            # SEGURANÇA: `col` vem desta tupla literal, nunca de entrada do
            # usuário — nome de coluna não é parametrizável em SQL.
            colunas_existentes = {
                r[1].upper() for r in conn.execute("PRAGMA table_info(contratos)")
            }
            for col in ('ORGAO', 'ORGÃO', 'CLIENTE', 'ORGAO_CLIENTE'):
                if col not in colunas_existentes:
                    continue
                try:
                    cur = conn.execute(
                        f'SELECT DISTINCT "{col}" FROM contratos '
                        f'WHERE "{col}" IS NOT NULL AND "{col}" != \'\''
                    )
                    for r in cur.fetchall():
                        v = str(r[0]).strip().upper()
                        if v and v != 'NAN':
                            clientes_set.add(v)
                except Exception as e:
                    logging.getLogger(__name__).debug(
                        f"clientes_disponiveis: coluna {col} ignorada ({e})")
            # Vendas
            try:
                cur = conn.execute("SELECT DISTINCT cliente FROM vendas WHERE cliente IS NOT NULL AND cliente != ''")
                for r in cur.fetchall():
                    v = str(r[0]).strip().upper()
                    if v and v != 'NAN':
                        clientes_set.add(v)
            except Exception:
                pass
            conn.close()
            return sorted(clientes_set)
        except Exception as e:
            logger.error(f"Erro ao buscar clientes disponíveis: {e}")
            return []

    def inserir_contratos(self, df, ano_minimo=None):
        """
        Substitui a tabela de contratos com os novos dados.
        Se ano_minimo for informado (ex: 2020), remove contratos com vigência
        anterior a esse ano.
        Preserva a tabela contratos_info_extra.
        """
        with self._write_lock:
            return self._inserir_contratos_locked(df, ano_minimo=ano_minimo)

    def _extrair_ano_vigencia(self, df):
        """Extrai o ano da vigência (ou data_contrato como fallback)."""
        from services.utils import parse_series_datetime_robust

        if 'vigencia' in df.columns:
            dt = parse_series_datetime_robust(df['vigencia'])
            anos = dt.dt.year
            if anos.notna().any():
                return anos
        if 'data_contrato' in df.columns:
            dt = parse_series_datetime_robust(df['data_contrato'])
            return dt.dt.year
        return None

    def _inserir_contratos_locked(self, df, ano_minimo=None):
        """Implementação interna — chamada apenas com _write_lock adquirido.
        Se ano_minimo for informado, remove contratos anteriores."""
        conn = self.get_connection()
        cursor = conn.cursor()
        try:
            # Normaliza colunas do DF para o banco
            def norm(s):
                return str(s).strip().upper().replace("Ê","E").replace("Ã","A").replace("Ó","O").replace("º","").replace(" ", "")
            aliases = {
                'contrato': ['CONTRATO', 'Nº CONTRATO', 'N CONTRATO', 'NUMERO CONTRATO', 'CODIGO', 'CÓDIGO'],
                'orgao': ['ÓRGÃO', 'ORGAO'], 'uf_cliente': ['UFCLIENTE', 'UF CLIENTE', 'UF', 'ESTADO', 'UF DO CLIENTE'],
                'data_contrato': ['DATA DO CONTRATO', 'DATA CONTRATO'], 'vigencia': ['VIGÊNCIA', 'VIGENCIA'],
                'descricao': ['DESCRIÇÃO', 'DESCRICAO'], 'principio_ativo': ['PRINCIPIO ATIVO'],
                'laboratorio': ['LABORATÓRIO', 'LABORATORIO'], 'modalidade': ['MODALIDADE'],
                'qtd_contratada': ['QTD'], 'valor_unt': ['VALOR UNT'], 'vl_total': ['VL TOTAL'],
                'faturado': ['FATURADO'], 'saldo': ['SALDO'],
                'taxa_conversao': ['TAXA DE CONVERSÃO', 'TAXA DE CONVERSAO'], 'performance': ['PERFORMANCE'],
                'qtd_pacientes': ['PACIENTES', 'Nº PACIENTES', 'N PACIENTES', 'QTD PACIENTES', 'QTDE PACIENTES'],
                'cnpj': ['CNPJ'], 'cod': ['COD'], 'item': ['ITEM'], 'esfera': ['ESFERA'], 'icms': ['ICMS'],
                'loja': ['LOJA'], 'uf_loja': ['UF'], 'processo': ['PROCESSO'],
                'unidade_tratamento': ['UNIDADE DE TRATAMENTO'], 'desconto_cap': ['DESCONTO CAP'],
                'prazo_entrega': ['PRAZO DE ENTREGA'], 'regional': ['REGIONAL'],
                'representante': ['REPRESENTANTE'], 'validade_exigida': ['VALIDADE EXIGIDA']
            }
            rename_final = {}
            for db_col, excel_names in aliases.items():
                for en in excel_names:
                    for excel_col in df.columns:
                        if norm(excel_col) == norm(en) or norm(en) in norm(excel_col):
                            if excel_col not in rename_final:
                                rename_final[excel_col] = db_col
                            break
                    else:
                        continue
                    break
            df_banco = df.rename(columns=rename_final)

            # ── Filtra por ano mínimo (se informado) ──
            if ano_minimo is not None:
                anos = self._extrair_ano_vigencia(df_banco)
                if anos is not None:
                    antes = len(df_banco)
                    mask_manter = anos.isna() | (anos >= ano_minimo)
                    df_banco = df_banco[mask_manter].copy()
                    removidos = antes - len(df_banco)
                else:
                    removidos = 0
            else:
                removidos = 0

            # Colunas para inserir (exclui qtd_pacientes que vai para info_extra)
            cols_tabela_contratos = {k for k in aliases.keys() if k != 'qtd_pacientes'}
            valid_cols = [c for c in df_banco.columns if c in cols_tabela_contratos]
            df_para_inserir = df_banco[[c for c in valid_cols]].copy()

            # Limpa e insere
            cursor.execute("DELETE FROM contratos")
            if not df_para_inserir.empty:
                df_para_inserir.to_sql('contratos', conn, if_exists='append', index=False)
            conn.commit()

            # Se o Excel tiver coluna de pacientes: atualiza info_extra
            if 'qtd_pacientes' in df_banco.columns:
                # O CNPJ é parte da chave desde 07/12/2026: sem ele, o nº de
                # pacientes de um órgão caía no outro com o mesmo contrato.
                if 'cnpj' not in df_banco.columns:
                    df_banco['cnpj'] = None
                df_pac = df_banco[['contrato', 'descricao', 'orgao', 'data_contrato', 'vigencia', 'qtd_pacientes', 'cnpj']].copy()
                df_pac = df_pac.dropna(subset=['contrato', 'descricao', 'orgao'])
                df_pac['qtd_pacientes'] = pd.to_numeric(df_pac['qtd_pacientes'], errors='coerce').fillna(0).astype(int)
                df_pac['_dt'] = pd.to_datetime(df_pac['data_contrato'], errors='coerce').fillna(
                    pd.to_datetime(df_pac['vigencia'], errors='coerce')
                )
                df_pac = df_pac.sort_values(['orgao', 'descricao', '_dt'], ascending=[True, True, False])
                df_mais_recente = df_pac.drop_duplicates(subset=['orgao', 'descricao'], keep='first')
                sem_cnpj = 0
                for _, row in df_mais_recente.iterrows():
                    if pd.notna(row['contrato']) and pd.notna(row['descricao']) and row['qtd_pacientes'] >= 0:
                        ok_pac, _ = self.salvar_info_contrato(
                            str(row['contrato']).strip(), str(row['descricao']).strip(), 'qtd_pacientes',
                            int(row['qtd_pacientes']), cnpj_orgao=row['cnpj'])
                        if not ok_pac and not chave_cnpj(row['cnpj']):
                            sem_cnpj += 1
                if sem_cnpj:
                    logging.getLogger(__name__).warning(
                        f"Importação de contratos: {sem_cnpj} nº de pacientes não gravado(s) "
                        f"porque a linha veio sem CNPJ do órgão.")

            msg = f"{len(df_para_inserir)} contratos importados."
            if removidos > 0:
                msg += f" {removidos} contratos anteriores a {ano_minimo} foram ignorados."
            return True, msg
        except Exception as e:
            return False, str(e)
        finally:
            conn.close()

    def salvar_info_contrato(self, contrato, descricao, campo, valor, data_referencia=None, cnpj_orgao=None):
        """
        Salva informação extra (pacientes ou estoque) para um item de contrato.
        campo: um dos campos permitidos em CAMPOS_INFO_CONTRATO
        data_referencia: data opcional para estoque_secretaria (YYYY-MM-DD).
                         Se omitida, usa CURRENT_TIMESTAMP.
        cnpj_orgao: CNPJ do órgão do contrato, com ou sem pontuação. Obrigatório
                    desde 07/12/2026: o mesmo contrato e item existe em mais de
                    um órgão, e sem o CNPJ o dado caía no órgão errado. Sem ele,
                    nada é gravado (não há como saber de quem é).
        """
        if campo not in CAMPOS_INFO_CONTRATO:
            return False, f"Campo '{campo}' não permitido."
        cnpj = chave_cnpj(cnpj_orgao)
        if not cnpj:
            return False, ("Falta o CNPJ do órgão: o mesmo contrato e item pode existir em "
                           "mais de um órgão, e o dado não foi gravado.")
        contrato = str(contrato or "").strip()
        descricao = str(descricao or "").strip()
        # SEGURANÇA: campo foi validado contra whitelist CAMPOS_INFO_CONTRATO acima.
        # Nomes de coluna não podem ser parametrizados em SQL; uso de f-string aqui é
        # intencional e seguro — campo pertence ao conjunto fixo e imutável da whitelist.
        assert campo in CAMPOS_INFO_CONTRATO, f"Violação de whitelist: '{campo}'"
        try:
            with self._write_lock:
                with self._conn_scope() as conn:
                    cursor = conn.cursor()
                    cursor.execute("SELECT id FROM contratos_info_extra WHERE cnpj_orgao = ? AND contrato = ? AND descricao = ?",
                                   (cnpj, contrato, descricao))
                    row = cursor.fetchone()
                    if campo == "estoque_secretaria":
                        # Sempre que lançar estoque secretaria, salva também a data do lançamento
                        data_sql = data_referencia if data_referencia else "CURRENT_TIMESTAMP"
                        if row:
                            if data_referencia:
                                cursor.execute(
                                    "UPDATE contratos_info_extra SET estoque_secretaria = ?, estoque_secretaria_data = ?, data_atualizacao = CURRENT_TIMESTAMP WHERE id = ?",
                                    (valor, data_referencia, row[0]),
                                )
                            else:
                                cursor.execute(
                                    "UPDATE contratos_info_extra SET estoque_secretaria = ?, estoque_secretaria_data = CURRENT_TIMESTAMP, data_atualizacao = CURRENT_TIMESTAMP WHERE id = ?",
                                    (valor, row[0]),
                                )
                        else:
                            if data_referencia:
                                cursor.execute(
                                    "INSERT INTO contratos_info_extra (cnpj_orgao, contrato, descricao, estoque_secretaria, estoque_secretaria_data) VALUES (?, ?, ?, ?, ?)",
                                    (cnpj, contrato, descricao, valor, data_referencia),
                                )
                            else:
                                cursor.execute(
                                    "INSERT INTO contratos_info_extra (cnpj_orgao, contrato, descricao, estoque_secretaria, estoque_secretaria_data) VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)",
                                    (cnpj, contrato, descricao, valor),
                                )
                        # Backup em arquivo
                        extra_data = {"estoque_secretaria": valor}
                        if data_referencia:
                            extra_data["estoque_secretaria_data"] = data_referencia
                        self._backup_upsert_extra(cnpj, contrato, descricao, extra_data)
                    else:
                        if row:
                            cursor.execute(
                                f"UPDATE contratos_info_extra SET {campo} = ?, data_atualizacao = CURRENT_TIMESTAMP WHERE id = ?",
                                (valor, row[0]),
                            )
                        else:
                            cursor.execute(
                                f"INSERT INTO contratos_info_extra (cnpj_orgao, contrato, descricao, {campo}) VALUES (?, ?, ?, ?)",
                                (cnpj, contrato, descricao, valor),
                            )
                        # Backup em arquivo
                        self._backup_upsert_extra(cnpj, contrato, descricao, {campo: valor})
            return True, "Informação salva."
        except Exception as e:
            return False, str(e)

    def carregar_mapa_equiv_clientes(self, conn=None, norm_fn=None):
        """
        Carrega mapa de equivalência de clientes (clientes_unificados).
        Retorna dict: (UF, nome_normalizado) -> set de nomes equivalentes.
        Função unificada — substitui replicações em vendas_service.py e cmm.py.

        norm_fn: função de normalização opcional. Se None, usa str.upper().strip()
                 (compatível com calcular_cmm_mat_contratos).
        """
        fechar = False
        if conn is None:
            conn = self.get_connection()
            fechar = True
        try:
            try:
                rows = conn.execute(
                    "SELECT uf, cliente_a, cliente_b FROM clientes_unificados"
                ).fetchall()
            except Exception:
                return {}
            equiv_map = {}
            for uf_eq, ca, cb in rows:
                uf_eq = str(uf_eq or "").strip().upper()
                if norm_fn is not None:
                    na = norm_fn(ca)
                    nb = norm_fn(cb)
                else:
                    na = str(ca or "").upper().strip()
                    nb = str(cb or "").upper().strip()
                equiv_map.setdefault((uf_eq, na), set()).add(nb)
                equiv_map.setdefault((uf_eq, nb), set()).add(na)
            return equiv_map
        finally:
            if fechar:
                conn.close()

    def carregar_contratos_gerencial(self, data_min=None, ano=None, ufs=None):
        """
        Carrega contratos fazendo join com info extra.
        - data_min: ex. '2024-01-01' -> só contratos com vigencia >= essa data
        - ano: ex. 2023 -> só contratos daquele ano (ignora data_min)
        - ufs: lista de UFs do escopo do usuário -> vai para o WHERE
          (PLANO_ESCALA_100, etapa 4). None = todas; lista vazia = nenhuma.
        - Sem parâmetros: carrega TODOS os contratos (para bater com a planilha importada)
        """
        conn = self.get_read_connection()
        try:
            # CORRIGIDO em 07/12/2026: a junção era só (contrato, descricao), e
            # o dado extra de um órgão aparecia no outro com o mesmo contrato.
            # A linha sem CNPJ (ambígua na migração) não aparece em órgão
            # nenhum. O TRIM no número do contrato: a tela grava sem espaço,
            # e 27 linhas de `contratos` têm espaço nas pontas — antes o dado
            # digitado nelas sumia ao recarregar.
            query = f"""
                SELECT
                    c.*,
                    cie.qtd_pacientes,
                    cie.estoque_manual,
                    cie.estoque_secretaria,
                    cie.estoque_secretaria_data,
                    cie.estoque_calculado,
                    cie.cmm_override,
                    cie.prioridade,
                    cie.oportunidade
                FROM contratos c
                LEFT JOIN contratos_info_extra cie
                       ON cie.cnpj_orgao <> ''
                      AND cie.cnpj_orgao = {SQL_CHAVE_CNPJ.format("c.cnpj")}
                      AND cie.contrato = TRIM(c.contrato)
                      AND cie.descricao = TRIM(c.descricao)
            """
            where_parts = []
            params = []
            if ano is not None:
                where_parts.append("""
                    ( (c.vigencia >= ? AND c.vigencia < ?)
                      OR (c.data_contrato >= ? AND c.data_contrato < ?) )
                """)
                params.extend([f"{ano}-01-01", f"{ano+1}-01-01", f"{ano}-01-01", f"{ano+1}-01-01"])
            elif data_min is not None:
                where_parts.append("( c.vigencia >= ? )")
                params.append(data_min)
            if ufs is not None:
                ufs_ok = [str(u).strip().upper() for u in ufs if str(u).strip()]
                if ufs_ok:
                    where_parts.append(
                        f"( UPPER(TRIM(c.uf_cliente)) IN ({','.join('?' * len(ufs_ok))}) )")
                    params.extend(ufs_ok)
                else:
                    where_parts.append("( 1=0 )")
            if where_parts:
                query += " WHERE " + " AND ".join(where_parts)
            df = pd.read_sql_query(query, conn, params=params if params else None)
            return df
        except Exception as e:
            logging.getLogger(__name__).error(f"Erro ao carregar contratos: {e}")
            return pd.DataFrame()

    def salvar_ajuste_estoque(self, produto, laboratorio, cliente, quantidade):
        """Salva um novo ajuste de estoque manual."""
        try:
            with self._write_lock:
                conn = self.get_connection()
                cursor = conn.cursor()
                try:
                    cursor.execute('''
                        INSERT INTO ajustes_estoque (produto, laboratorio, cliente, quantidade_real)
                        VALUES (?, ?, ?, ?)
                    ''', (produto, laboratorio, cliente, quantidade))
                    conn.commit()
                    return True, "Estoque ajustado com sucesso."
                finally:
                    conn.close()
        except Exception as e:
            return False, str(e)

    def carregar_ajustes_estoque(self):
        """Carrega o ÚLTIMO ajuste de estoque para cada produto/laboratório/cliente."""
        conn = self.get_connection()
        try:
            # Pega apenas o último ajuste de cada chave composta
            query = """
                SELECT produto, laboratorio, cliente, quantidade_real, data_ajuste
                FROM ajustes_estoque
                WHERE id IN (
                    SELECT MAX(id) 
                    FROM ajustes_estoque 
                    GROUP BY produto, laboratorio, cliente
                )
            """
            df = pd.read_sql_query(query, conn)
            # Converte data_ajuste para datetime
            df["data_ajuste"] = pd.to_datetime(df["data_ajuste"])
            return df
        except Exception as e:
            logging.getLogger(__name__).error(f"Erro ao carregar ajustes: {e}")
            return pd.DataFrame()
        finally:
            conn.close()

    def salvar_pacientes_vendas(self, produto, laboratorio, cliente, uf, qtd_pacientes):
        """Salva Nº Pacientes para produto/lab/cliente/uf (upsert)."""
        try:
            with self._write_lock:
                conn = self.get_connection()
                cursor = conn.cursor()
                try:
                    cursor.execute("SELECT id FROM pacientes_vendas WHERE produto=? AND laboratorio=? AND cliente=? AND uf=?",
                                   (produto, laboratorio, cliente or "", uf or ""))
                    row = cursor.fetchone()
                    qtd = int(qtd_pacientes)
                    if row:
                        cursor.execute("UPDATE pacientes_vendas SET qtd_pacientes=?, data_atualizacao=CURRENT_TIMESTAMP WHERE id=?",
                                      (qtd, row[0]))
                    else:
                        cursor.execute("INSERT INTO pacientes_vendas (produto, laboratorio, cliente, uf, qtd_pacientes) VALUES (?,?,?,?,?)",
                                      (produto, laboratorio, cliente or "", uf or "", qtd))
                    conn.commit()
                    return True, "Nº Pacientes salvo."
                finally:
                    conn.close()
        except Exception as e:
            return False, str(e)

    def carregar_pacientes_vendas(self):
        """Carrega Nº Pacientes por produto/laboratório/cliente/uf."""
        conn = self.get_connection()
        try:
            query = "SELECT produto, laboratorio, cliente, uf, qtd_pacientes FROM pacientes_vendas"
            return pd.read_sql_query(query, conn)
        except Exception as e:
            logging.getLogger(__name__).error(f"Erro ao carregar pacientes: {e}")
            return pd.DataFrame()
        finally:
            conn.close()

    # ── Histórico de arquivos importados ─────────────────────────────

    def arquivo_ja_importado(self, nome_arquivo):
        """Verifica se um arquivo já foi importado anteriormente."""
        conn = self.get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT 1 FROM arquivos_importados WHERE nome_arquivo = ?",
                (str(nome_arquivo).strip(),)
            )
            return cursor.fetchone() is not None
        except Exception:
            return False
        finally:
            conn.close()

    def salvar_arquivo_importado(self, nome_arquivo, total_registros=0):
        """Registra um arquivo como importado."""
        conn = self.get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT OR IGNORE INTO arquivos_importados (nome_arquivo, total_registros) VALUES (?, ?)",
                (str(nome_arquivo).strip(), int(total_registros))
            )
            conn.commit()
            return True
        except Exception:
            return False
        finally:
            conn.close()

    def listar_arquivos_importados(self):
        """Lista todos os arquivos já importados."""
        conn = self.get_connection()
        try:
            return pd.read_sql_query(
                "SELECT nome_arquivo, data_importacao, total_registros FROM arquivos_importados ORDER BY data_importacao DESC",
                conn
            )
        except Exception:
            return pd.DataFrame()
        finally:
            conn.close()

    def limpar_arquivos_importados(self):
        """Limpa o histórico de arquivos importados (força reimportação completa)."""
        conn = self.get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM arquivos_importados")
            conn.commit()
            return True
        except Exception:
            return False
        finally:
            conn.close()

    def listar_clientes_unificados(self):
        """Lista todas as unificações de clientes (uf, cliente_a, cliente_b)."""
        conn = self.get_connection()
        try:
            return pd.read_sql_query(
                "SELECT id, uf, cliente_a, cliente_b, data_criacao FROM clientes_unificados ORDER BY uf, cliente_a",
                conn
            )
        except Exception as e:
            logging.getLogger(__name__).error(f"Erro ao listar unificações: {e}")
            return pd.DataFrame()
        finally:
            conn.close()

    def adicionar_cliente_unificado(self, uf, cliente_a, cliente_b):
        """Adiciona unificação: cliente_a e cliente_b são o mesmo para esta UF."""
        uf = str(uf or "").strip().upper()
        cliente_a = str(cliente_a or "").strip()
        cliente_b = str(cliente_b or "").strip()
        if not uf or not cliente_a or not cliente_b:
            return False, "UF e ambos os nomes de cliente são obrigatórios."
        if cliente_a.upper() == cliente_b.upper():
            return False, "Os dois nomes devem ser diferentes."
        # Normaliza ordem para evitar duplicatas (menor alfabeticamente primeiro)
        if cliente_a.upper() > cliente_b.upper():
            cliente_a, cliente_b = cliente_b, cliente_a
        try:
            with self._conn_scope() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "INSERT OR IGNORE INTO clientes_unificados (uf, cliente_a, cliente_b) VALUES (?, ?, ?)",
                    (uf, cliente_a, cliente_b)
                )
                conn.commit()
                if cursor.rowcount > 0:
                    return True, "Unificação adicionada."
                return False, "Esta unificação já existe."
        except Exception as e:
            return False, str(e)

    def remover_cliente_unificado(self, id_unif):
        """Remove uma unificação pelo ID."""
        try:
            with self._conn_scope() as conn:
                conn.execute("DELETE FROM clientes_unificados WHERE id = ?", (int(id_unif),))
                conn.commit()
            return True, "Unificação removida."
        except Exception as e:
            return False, str(e)

    def obter_clientes_equivalentes(self, cliente, uf):
        """Retorna set de nomes de clientes equivalentes (incluindo o próprio) para matching."""
        cliente = str(cliente or "").strip()
        uf = str(uf or "").strip().upper()
        if not cliente or not uf:
            return {cliente} if cliente else set()
        conn = self.get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                """SELECT cliente_a, cliente_b FROM clientes_unificados WHERE uf = ? AND (cliente_a = ? OR cliente_b = ?)""",
                (uf, cliente, cliente)
            )
            equivalentes = {cliente}
            for row in cursor.fetchall():
                equivalentes.add(row[0].strip())
                equivalentes.add(row[1].strip())
            return equivalentes
        except Exception as e:
            return {cliente}
        finally:
            conn.close()

    def get_all_hashes(self):
        """Retorna um set com todos os hashes de registro já existentes."""
        conn = self.get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("SELECT hash_registro FROM vendas WHERE hash_registro IS NOT NULL")
            return set(row[0] for row in cursor.fetchall())
        except sqlite3.Error:
            return set()
        finally:
            conn.close()

    #: Marca em app_meta que os hashes já foram recalculados pela fórmula nova.
    META_HASH_RECALC = "vendas_hash_canonico"

    def recalcular_hashes_vendas(self, forcar: bool = False) -> dict:
        """Recalcula `hash_registro` de todas as vendas pela fórmula canônica.

        Por que é necessário: existiam três fórmulas de hash no sistema, e os
        66 mil registros gravados vieram de uma delas, que hasheava o
        DataFrame em memória com os tipos que o Excel tinha entregado. Nem o
        próprio código conseguia reproduzir aquele valor a partir do que está
        no banco — o que torna o hash inútil como chave de deduplicação.

        Recalcular é seguro: `hash_registro` é dado derivado, nada além da
        deduplicação depende dele. Roda uma vez só, salvo `forcar=True`.
        """
        # O marcador guarda a VERSÃO da fórmula, não um "1" genérico.
        #
        # Antes era `== "1"`, o que criava uma armadilha: bastava a fórmula do
        # hash mudar para os hashes gravados ficarem obsoletos SEM que o
        # recálculo voltasse a rodar — o flag já estava marcado. Guardando a
        # versão, mudar a fórmula (subindo VERSAO_HASH_VENDA) reagenda o
        # recálculo sozinho, e é isso que impede a base de duplicar depois de
        # cada ajuste na chave de deduplicação.
        from services.utils import VERSAO_HASH_VENDA
        _versao_atual = str(VERSAO_HASH_VENDA)
        _versao_gravada = str(self.get_meta(self.META_HASH_RECALC, ""))
        if not forcar and _versao_gravada == _versao_atual:
            return {"ok": True, "pulado": True, "atualizados": 0}
        if _versao_gravada and _versao_gravada != _versao_atual:
            logging.warning(
                "Fórmula do hash de vendas mudou (versão %s -> %s): recalculando os "
                "hashes gravados. Sem isso a deduplicação não reconheceria a base "
                "existente e a próxima importação duplicaria tudo.",
                _versao_gravada or "1", _versao_atual)

        import pandas as pd
        from services.utils import hash_venda, CAMPOS_HASH_VENDA

        # A lista de colunas é DERIVADA de CAMPOS_HASH_VENDA, não escrita à mão.
        #
        # ATENÇÃO (corrigido em 04/08/2026) — este era o bug mais caro do
        # sistema. O SELECT era escrito manualmente e cobria 7 dos 9 campos do
        # hash: faltavam `valor_total` e `uf`. Como `hash_venda` substitui
        # coluna ausente por string vazia, o recálculo gravava hashes
        # calculados com VALOR_TOTAL e UF vazios — valores que a importação
        # NUNCA produz.
        #
        # Efeito em cadeia: este método roda automaticamente na subida da API
        # (uma vez, marcado em app_meta). Depois dele, TODO hash gravado deixou
        # de bater com o que a importação calcula. O `INSERT OR IGNORE` parou
        # de ignorar, e cada importação reinseriu a base inteira. Os relatórios
        # são cumulativos — cada `ADM VENDAS LT <mês>` traz o histórico desde
        # 2024 — então bastou uma importação para multiplicar tudo.
        #
        # Derivar do CAMPOS_HASH_VENDA garante que adicionar campo ao hash não
        # deixe este método para trás. `tests/test_hash_recalculo.py` falha se
        # alguém reintroduzir a lista manual.
        _cols_sql = ", ".join(f"{c.lower()} AS {c}" for c in CAMPOS_HASH_VENDA)

        conn = self.get_connection()
        try:
            df = pd.read_sql_query(f"SELECT id, {_cols_sql} FROM vendas", conn)
            if df.empty:
                self.set_meta(self.META_HASH_RECALC, _versao_atual)
                return {"ok": True, "atualizados": 0}

            df["novo"] = hash_venda(df)
            conn.executemany("UPDATE vendas SET hash_registro=? WHERE id=?",
                             list(zip(df["novo"], df["id"])))
            conn.commit()

            repetidos = conn.execute(
                "SELECT COUNT(*) FROM (SELECT hash_registro FROM vendas "
                "GROUP BY 1 HAVING COUNT(*) > 1)").fetchone()[0]
        finally:
            conn.close()

        self.set_meta(self.META_HASH_RECALC, _versao_atual)
        logging.info("Hashes de vendas recalculados: %d linhas, %d hashes repetidos.",
                     len(df), repetidos)
        return {"ok": True, "atualizados": len(df), "hashes_repetidos": repetidos}

    def promover_hash_para_unique(self) -> dict:
        """Torna `hash_registro` UNIQUE — o que faz o INSERT OR IGNORE valer.

        Só funciona com a base já sem hashes repetidos. Falha de propósito em
        vez de apagar linha sozinha: decidir o que fazer com venda duplicada é
        chamada de negócio, não de migração.
        """
        conn = self.get_connection()
        try:
            rep = conn.execute(
                "SELECT COUNT(*) FROM (SELECT hash_registro FROM vendas "
                "GROUP BY 1 HAVING COUNT(*) > 1)").fetchone()[0]
            if rep:
                return {"ok": False, "hashes_repetidos": rep,
                        "erro": f"Ainda há {rep} hashes repetidos. "
                                "Resolva as duplicatas antes de tornar o índice único."}
            conn.execute("DROP INDEX IF EXISTS idx_vendas_hash")
            conn.execute("CREATE UNIQUE INDEX idx_vendas_hash ON vendas(hash_registro)")
            conn.commit()
        finally:
            conn.close()
        return {"ok": True, "mensagem": "hash_registro agora é UNIQUE."}

    def recriar_tabela_vendas(self):
        """Recria a tabela de vendas sem a constraint UNIQUE."""
        conn = self.get_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("DROP TABLE IF EXISTS vendas")
            conn.commit()
            self.init_db()
            return True, "Tabela recriada com sucesso."
        except Exception as e:
            return False, str(e)
        finally:
            conn.close()

    def limpar_tabela(self, tabela):
        """Limpa todos os dados de uma tabela. Usa whitelist para segurança."""
        tabela_lower = str(tabela).strip().lower()
        if tabela_lower not in TABELAS_PERMITIDAS:
            return False, f"Tabela '{tabela}' não permitida para limpeza."
        try:
            with self._conn_scope() as conn:
                conn.execute(f"DELETE FROM {tabela_lower}")
            return True, f"Tabela {tabela_lower} limpa com sucesso."
        except Exception as e:
            return False, str(e)

    # Tabelas que guardam dados digitados manualmente por um usuário (não vêm
    # de nenhuma importação de Excel/Outlook) — candidatas a serem preservadas
    # num reset, já que refazer esse preenchimento manual é trabalhoso:
    #   - contratos_info_extra: pacientes, estoque manual/secretaria/calculado,
    #     prioridade, oportunidade, cmm_override (por contrato+item)
    #   - ajustes_estoque: ajustes manuais de estoque (por produto/lab/cliente)
    #   - pacientes_vendas: nº de pacientes (por produto/lab/cliente/uf)
    #   - clientes_unificados: unificação manual de nomes de cliente por UF
    TABELAS_MANUAIS = (
        "contratos_info_extra", "ajustes_estoque", "pacientes_vendas", "clientes_unificados",
    )

    def zerar_banco_completo(self, preservar_manuais=False):
        """
        Reset TOTAL do banco de dados — apaga os dados importados/gerados
        (vendas, contratos, reservas, títulos, inadimplência, histórico de
        arquivos importados e metadados), preservando apenas a estrutura das
        tabelas. Usado para testar uma reimportação completa do zero.

        preservar_manuais: se True, NÃO apaga as tabelas de dados preenchidos
        manualmente por usuários (ver TABELAS_MANUAIS: pacientes, estoques,
        prioridades/oportunidade e unificações de clientes) — só os dados que
        vêm de importação são limpos.

        Não afeta: usuários/login (armazenados fora deste banco) nem o
        config.json. É uma ação destrutiva e irreversível — a confirmação
        (frase de segurança) deve ser validada ANTES de chamar este método,
        na camada do router.
        """
        resultado = {"tabelas_limpas": [], "tabelas_com_erro": [], "tabelas_preservadas": []}
        conn = None
        try:
            conn = self.get_connection()
            cursor = conn.cursor()

            # Tabelas de cache DataFrame→SQL: o schema (colunas) varia conforme
            # o Excel importado, então DROP evita colunas "fantasmas" de
            # importações antigas ficarem misturadas com o próximo import.
            for tabela in ("cache_reservas", "cache_contratos", "cache_relatorio_final", "cache_auditoria"):
                try:
                    cursor.execute(f"DROP TABLE IF EXISTS {tabela}")
                    resultado["tabelas_limpas"].append(tabela)
                except Exception as e:
                    resultado["tabelas_com_erro"].append([tabela, str(e)])

            # Tabelas com schema fixo (CREATE TABLE em init_db) — DELETE
            # preserva a estrutura/índices, sem precisar recriar nada.
            for tabela in (
                "vendas", "contratos", "contratos_info_extra", "ajustes_estoque",
                "pacientes_vendas", "clientes_unificados", "titulos",
                "inadimplencia", "arquivos_importados", "app_meta",
            ):
                if preservar_manuais and tabela in self.TABELAS_MANUAIS:
                    resultado["tabelas_preservadas"].append(tabela)
                    continue
                try:
                    cursor.execute(f"DELETE FROM {tabela}")
                    resultado["tabelas_limpas"].append(tabela)
                except Exception as e:
                    resultado["tabelas_com_erro"].append([tabela, str(e)])

            conn.commit()

            # Invalida o cache em memória de vendas para não servir dados obsoletos.
            self._vendas_cache_df = None
            self._vendas_cache_sig = None

            return len(resultado["tabelas_com_erro"]) == 0, resultado
        except Exception as e:
            resultado["erro_geral"] = str(e)
            return False, resultado
        finally:
            if conn:
                conn.close()

    def excluir_vendas_por_nfs(self, lista_nfs):
        """Exclui vendas que tenham o número da NF na lista fornecida."""
        if not lista_nfs: return True, "Lista de NFs vazia."
        
        conn = self.get_connection()
        cursor = conn.cursor()
        try:
            # SQLite tem limite de variáveis, então fazemos em lotes de 900
            lote_size = 900
            total_excluido = 0
            
            for i in range(0, len(lista_nfs), lote_size):
                lote = lista_nfs[i:i+lote_size]
                placeholders = ','.join(['?'] * len(lote))
                cursor.execute(f"DELETE FROM vendas WHERE numero_nf IN ({placeholders})", lote)
                total_excluido += cursor.rowcount
                
            conn.commit()
            return True, f"{total_excluido} registros antigos excluídos baseados nas NFs prioritárias."
        except Exception as e:
            return False, str(e)
        finally:
            conn.close()

    def substituir_vendas_por_nfs(self, df, lista_nfs):
        """
        Substitui vendas das NFs informadas de forma atomica.
        Usado para ADM VENDAS: se a nova insercao falhar, as linhas antigas permanecem.
        """
        if not lista_nfs:
            return self.inserir_vendas(df)

        conn = self.get_connection()
        cursor = conn.cursor()
        try:
            cols_esperadas = ['DATA_EMISSAO', 'PRODUTO', 'LABORATORIO', 'QUANTIDADE', 'VALOR_TOTAL', 'CLIENTE', 'UF', 'ARQUIVO_ORIGEM', 'HASH_REGISTRO', 'NUMERO_NF', 'SERIE_NF', 'OBSERVACOES', 'EMPENHO', 'MODALIDADE', 'CONTRATO']
            for col in cols_esperadas:
                if col not in df.columns:
                    df[col] = None

            df_to_save = df[cols_esperadas].copy()
            df_to_save.columns = [c.lower() for c in df_to_save.columns]
            df_to_save = df_to_save.where(pd.notna(df_to_save), None)

            registros = list(df_to_save.itertuples(index=False, name=None))
            if not registros:
                return True, "Nenhum registro para substituir."

            cursor.execute("BEGIN")

            lote_size = 900
            total_excluido = 0
            nfs_limpas = [str(nf).strip() for nf in lista_nfs if str(nf).strip()]
            for i in range(0, len(nfs_limpas), lote_size):
                lote = nfs_limpas[i:i+lote_size]
                placeholders = ','.join(['?'] * len(lote))
                cursor.execute(f"DELETE FROM vendas WHERE numero_nf IN ({placeholders})", lote)
                total_excluido += cursor.rowcount

            cols = ", ".join([c.lower() for c in cols_esperadas])
            placeholders = ", ".join(["?"] * len(cols_esperadas))
            cursor.executemany(
                f"INSERT OR IGNORE INTO vendas ({cols}) VALUES ({placeholders})",
                registros,
            )
            registros_inseridos = cursor.rowcount
            conn.commit()
            return True, f"{registros_inseridos} registros ADM inseridos; {total_excluido} registros antigos substituídos."
        except Exception as e:
            conn.rollback()
            return False, str(e)
        finally:
            conn.close()

    def inserir_vendas(self, df):
        """
        Insere um DataFrame de vendas no banco.
        O DF deve ter as colunas normalizadas:
        DATA_EMISSAO, PRODUTO, LABORATORIO, QUANTIDADE, VALOR_TOTAL, CLIENTE, UF, ARQUIVO_ORIGEM, HASH_REGISTRO, NUMERO_NF, SERIE_NF, OBSERVACOES, EMPENHO, MODALIDADE, CONTRATO
        """
        conn = self.get_connection()
        try:
            # Garante que as colunas existam, preenchendo com None se faltar
            cols_esperadas = ['DATA_EMISSAO', 'PRODUTO', 'LABORATORIO', 'QUANTIDADE', 'VALOR_TOTAL', 'CLIENTE', 'UF', 'ARQUIVO_ORIGEM', 'HASH_REGISTRO', 'NUMERO_NF', 'SERIE_NF', 'OBSERVACOES', 'EMPENHO', 'MODALIDADE', 'CONTRATO']
            for col in cols_esperadas:
                if col not in df.columns:
                    df[col] = None
            
            # Seleciona apenas as colunas certas na ordem certa (exceto ID e data_importacao)
            df_to_save = df[cols_esperadas].copy()
            
            # Renomeia para bater com o banco (lowercase)
            df_to_save.columns = [c.lower() for c in df_to_save.columns]
            
            # Usa INSERT OR IGNORE para pular duplicados baseados no hash_registro
            df_to_save.to_sql('temp_vendas', conn, if_exists='replace', index=False)
            
            cursor = conn.cursor()
            cols = ", ".join([c.lower() for c in cols_esperadas])
            cursor.execute(f'''
                INSERT OR IGNORE INTO vendas ({cols})
                SELECT {cols} FROM temp_vendas
            ''')
            cursor.execute("DROP TABLE temp_vendas")
            
            registros_inseridos = cursor.rowcount
            conn.commit()
            return True, f"{registros_inseridos} novos registros importados."
        except Exception as e:
            return False, str(e)
        finally:
            conn.close()

    def _build_vendas_query(self, filtros=None):
        """Constrói query SQL e params para consulta de vendas.
        Retorna (query_where, params) — a query começa com 'WHERE 1=1'.
        Útil para COUNT(*) sem carregar linhas."""
        query = "WHERE 1=1"
        params = []

        if filtros:
            if filtros.get('uf'):
                ufs = [u.strip() for u in filtros['uf'].split(';') if u.strip()]
                if ufs:
                    placeholders = ','.join(['?'] * len(ufs))
                    query += f" AND uf IN ({placeholders})"
                    params.extend(ufs)

            if filtros.get('laboratorio'):
                query += " AND laboratorio LIKE ?"
                params.append(f"%{filtros['laboratorio']}%")

            if filtros.get('produto'):
                query += " AND produto LIKE ?"
                params.append(f"%{filtros['produto']}%")

            if filtros.get('principio'):
                query += " AND produto LIKE ?"
                params.append(f"%{filtros['principio']}%")

            if filtros.get('cliente'):
                query += " AND cliente LIKE ?"
                params.append(f"%{filtros['cliente']}%")

            if filtros.get('clientes_equivalentes'):
                clientes = filtros['clientes_equivalentes']
                if isinstance(clientes, (list, set)):
                    clientes = [str(c).strip() for c in clientes if c]
                if clientes:
                    conds = " OR ".join(["LOWER(TRIM(cliente)) = LOWER(?)" for _ in clientes])
                    query += f" AND ({conds})"
                    params.extend(clientes)

            if filtros.get('contrato'):
                query += " AND contrato LIKE ?"
                params.append(f"%{filtros['contrato']}%")

            if filtros.get('doc'):
                query += " AND (empenho LIKE ? OR observacoes LIKE ? OR numero_nf LIKE ?)"
                doc_val = f"%{filtros['doc']}%"
                params.extend([doc_val, doc_val, doc_val])

            if filtros.get('data_inicio'):
                query += " AND data_emissao >= ?"
                params.append(str(filtros['data_inicio']))
            if filtros.get('data_fim'):
                query += " AND data_emissao <= ?"
                params.append(str(filtros['data_fim']))

            ano_val = filtros.get('ano')
            mes_val = filtros.get('mes')
            dia_val = filtros.get('dia')

            if ano_val:
                try:
                    ano = int(ano_val)
                    if mes_val:
                        mes = int(mes_val)
                        if dia_val:
                            dia = int(dia_val)
                            query += " AND data_emissao = ?"
                            params.append(f"{ano:04d}-{mes:02d}-{dia:02d}")
                        else:
                            _, ultimo_dia = calendar.monthrange(ano, mes)
                            query += " AND data_emissao >= ? AND data_emissao <= ?"
                            params.extend([f"{ano:04d}-{mes:02d}-01", f"{ano:04d}-{mes:02d}-{ultimo_dia:02d}"])
                    else:
                        query += " AND data_emissao >= ? AND data_emissao <= ?"
                        params.extend([f"{ano:04d}-01-01", f"{ano:04d}-12-31"])
                except Exception:
                    if ano_val:
                        query += " AND strftime('%Y', data_emissao) = ?"
                        params.append(ano_val)
                    if mes_val:
                        query += " AND strftime('%m', data_emissao) = ?"
                        params.append(f"{int(mes_val):02d}")
                    if dia_val:
                        query += " AND strftime('%d', data_emissao) = ?"
                        params.append(f"{int(dia_val):02d}")
            else:
                if mes_val:
                    query += " AND strftime('%m', data_emissao) = ?"
                    params.append(f"{int(mes_val):02d}")
                if dia_val:
                    query += " AND strftime('%d', data_emissao) = ?"
                    params.append(f"{int(dia_val):02d}")

        return query, params

    def contar_vendas(self, filtros=None):
        """Retorna apenas a contagem de vendas (sem carregar dados)."""
        conn = self.get_read_connection()
        try:
            where, params = self._build_vendas_query(filtros)
            row = conn.execute(f"SELECT COUNT(*) FROM vendas {where}", params).fetchone()
            return row[0] if row else 0
        except Exception as e:
            logging.getLogger(__name__).error(f"Erro ao contar vendas: {e}")
            return 0

    def carregar_vendas(self, filtros=None, limite=None, offset=None):
        """
        Carrega vendas do banco com filtros opcionais.
        filtros: dict com chaves 'data_inicio', 'data_fim', 'uf', 'laboratorio', 'produto'
        limite/offset: paginação — evita carregar tudo em memória.
        """
        conn = self.get_read_connection()

        # Cache em memória para o caso SEM filtros (hot path do CMM/contratos).
        # Auto-invalida por assinatura barata (nº de linhas + maior rowid): assim que
        # vendas são importadas/alteradas, a assinatura muda e o cache é refeito.
        sig = None
        usar_cache = (not filtros) and (limite is None) and (offset is None)
        if usar_cache:
            try:
                sig = conn.execute("SELECT COUNT(*), COALESCE(MAX(rowid), 0) FROM vendas").fetchone()
            except Exception:
                sig = None
            if (sig is not None
                    and getattr(self, "_vendas_cache_df", None) is not None
                    and getattr(self, "_vendas_cache_sig", None) == sig):
                return self._vendas_cache_df.copy()

        where, params = self._build_vendas_query(filtros)
        query = f"SELECT * FROM vendas {where}"

        if limite is not None:
            query += f" LIMIT {int(limite)}"
            if offset is not None:
                query += f" OFFSET {int(offset)}"

        try:
            df = pd.read_sql_query(query, conn, params=params)
            if usar_cache and (sig is not None):
                self._vendas_cache_df = df.copy()
                self._vendas_cache_sig = sig
            return df
        except Exception as e:
            logging.getLogger(__name__).error(f"Erro ao carregar vendas: {e}")
            return pd.DataFrame()

    def buscar_vendas_por_termo(self, termo, contrato=None):
        """Busca vendas por termo em empenho, nº NF, contrato, observações e
        arquivo de origem; opcionalmente filtra por contrato.

        A semântica é SUBSTRING (o mesmo que `LIKE '%termo%'`) e não muda com o
        FTS ligado ou desligado — é por isso que o índice usa tokenizer
        `trigram`. Ver o comentário de FTS_VENDAS_HABILITADO no topo do módulo.
        """
        termo_clean = str(termo).strip()

        conn = self.get_read_connection()
        try:
            # Caminho rápido pelo FTS5, quando habilitado.
            #
            # Termos com menos de 3 caracteres NÃO passam pelo FTS: o trigram
            # indexa trigramas, então qualquer termo mais curto casa zero
            # linhas — e devolver zero seria um resultado errado, não um
            # resultado vazio. Esses vão direto pro LIKE.
            try:
                fts_test = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='vendas_fts'"
                ).fetchone()
                if fts_test and len(termo_clean) >= 3:
                    conn.execute("SELECT 1 FROM vendas_fts LIMIT 1")
                    query = """
                        SELECT v.* FROM vendas v
                        INNER JOIN vendas_fts fts ON v.id = fts.rowid
                        WHERE vendas_fts MATCH ?
                    """
                    # O termo vai como FRASE entre aspas duplas. Sem isso,
                    # qualquer termo com caractere especial da sintaxe FTS5
                    # (`-`, `:`, `*`, `(`, `"`, ou a palavra NEAR/AND/OR) gera
                    # erro de sintaxe e a busca despenca pro fallback LIKE —
                    # que é justamente o que se quer evitar. Números de NF e
                    # empenho ("2026NE000123", "12345-6") caem nesse caso.
                    params = ['"' + termo_clean.replace('"', '""') + '"']
                    if contrato:
                        query += " AND v.contrato LIKE ?"
                        params.append(f"%{str(contrato).strip()}%")
                    df = pd.read_sql_query(query, conn, params=params)
                    return df
            except Exception:
                pass

            # Fallback: LIKE
            termo_busca = f"%{termo_clean}%"
            cursor = conn.cursor()
            cursor.execute("PRAGMA table_info(vendas)")
            colunas_info = cursor.fetchall()
            colunas = [info[1] for info in colunas_info]

            condicoes = []
            params = []

            condicoes_termo = []
            if "empenho" in colunas:
                condicoes_termo.append("empenho LIKE ?")
                params.append(termo_busca)
            if "observacoes" in colunas:
                condicoes_termo.append("observacoes LIKE ?")
                params.append(termo_busca)
            if "numero_nf" in colunas:
                condicoes_termo.append("numero_nf LIKE ?")
                params.append(termo_busca)
            if "arquivo_origem" in colunas:
                condicoes_termo.append("arquivo_origem LIKE ?")
                params.append(termo_busca)

            if not condicoes_termo:
                return pd.DataFrame()

            where_clause = f"({' OR '.join(condicoes_termo)})"

            if contrato and "contrato" in colunas:
                contrato_clean = str(contrato).strip()
                if contrato_clean:
                    where_clause += " AND contrato LIKE ?"
                    params.append(f"%{contrato_clean}%")

            query = f"SELECT * FROM vendas WHERE {where_clause}"

            df = pd.read_sql_query(query, conn, params=params)
            return df
        except Exception as e:
            logging.getLogger(__name__).error(f"Erro ao buscar vendas por termo: {e}")
            return pd.DataFrame()

    # --- MÉTODOS DE CACHE PARA DATA FRAMES ---
    def salvar_dataframe(self, df, nome_tabela):
        """Salva um DataFrame no banco SQLite. Usa whitelist para segurança."""
        if df.empty:
            return False, "DataFrame vazio."
        nome_lower = str(nome_tabela).strip().lower()
        if nome_lower not in TABELAS_PERMITIDAS:
            return False, f"Tabela '{nome_tabela}' nao permitida para cache."
        try:
            df_save = df.copy()
            for col in df_save.columns:
                if df_save[col].dtype == 'object':
                    df_save[col] = df_save[col].apply(lambda x: str(x) if x is not None and not pd.isna(x) else None)
            # CACHE DUPLICADO (corrigido em 01/10/2026): `to_sql(replace)` faz
            # DROP + CREATE + INSERT em passos separados. Duas gravações ao
            # mesmo tempo (duas abas abrindo o Relatório logo depois de uma
            # importação, cada uma com "cache miss") se intercalavam: B
            # recriava a tabela, A e B inseriam nela — e o cache ficava com
            # TODAS as linhas em dobro. Medido: cache_relatorio_final com
            # 25.820 linhas = exatamente 2 × 12.910 de um processamento limpo;
            # as 555 reservas atuais apareciam duas vezes cada.
            # Evidência no próprio cache: as cópias estavam INTERCALADAS (rowid
            # da 2ª cópia começava em 5.648, no meio da 1ª) — dois INSERTs na
            # mesma tabela ao mesmo tempo.
            # Agora: lock no processo + cada gravação escreve na SUA tabela
            # temporária e troca pela definitiva na MESMA transação (quem lê
            # nunca vê meia tabela, e duas gravações nunca se misturam).
            with _LOCK_SALVAR_DATAFRAME:
                with self._conn_scope() as conn:
                    # nome único: nem outro PROCESSO compartilha a tabela temporária
                    tmp = f"{nome_lower}__novo_{os.getpid()}_{threading.get_ident()}"
                    df_save.to_sql(tmp, conn, if_exists='replace', index=False)
                    conn.execute(f"DROP TABLE IF EXISTS [{nome_lower}]")
                    conn.execute(f"ALTER TABLE [{tmp}] RENAME TO [{nome_lower}]")
                    # 07/12/2026 (item 6 dos riscos): a tabela recriada com o
                    # MESMO número de linhas tinha a mesma assinatura de cache
                    # (COUNT, MAX(rowid)) — reimportar reservas mudando só STATUS
                    # e QTD não aparecia na tela. A marca muda a cada troca, na
                    # mesma transação, e entra na assinatura de quem faz cache.
                    conn.execute(
                        "INSERT INTO app_meta(chave, valor) VALUES(?, '1') ON CONFLICT(chave) "
                        "DO UPDATE SET valor = CAST(COALESCE(NULLIF(valor, ''), '0') AS INTEGER) + 1",
                        (f"versao_tabela:{nome_lower}",))
            return True, f"Tabela '{nome_lower}' salva com sucesso."
        except Exception as e:
            return False, f"Erro ao salvar tabela: {e}"

    def carregar_dataframe(self, nome_tabela):
        """Carrega um DataFrame do cache SQLite. Retorna DataFrame vazio se nao existir."""
        nome_lower = str(nome_tabela).strip().lower()
        if nome_lower not in TABELAS_PERMITIDAS:
            logging.getLogger(__name__).warning(
                f"Tabela '{nome_tabela}' nao permitida para cache."
            )
            return pd.DataFrame()
        try:
            with self._conn_scope() as conn:
                # Verifica se a tabela existe
                cursor = conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                    (nome_lower,)
                )
                if not cursor.fetchone():
                    return pd.DataFrame()
                df = pd.read_sql(f"SELECT * FROM [{nome_lower}]", conn)
            return df
        except Exception as e:
            logging.getLogger(__name__).error(
                f"Erro ao carregar tabela '{nome_tabela}': {e}"
            )
            return pd.DataFrame()
