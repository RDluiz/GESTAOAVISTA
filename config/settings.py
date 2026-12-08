"""
Configuracao e constantes do sistema GESTÃO A VISTA.
Prioridade: variaveis de ambiente (.env) > config.json > defaults.
"""
import json
import logging
import os
import pathlib
import re
import sys
import warnings

warnings.simplefilter(action="ignore", category=UserWarning)
warnings.simplefilter(action="ignore", category=FutureWarning)


def _dir_local():
    """Pasta do sistema (onde está o .env, o config.json e os dados).

    Desde 29/10/2026 é SEMPRE a pasta do código (a mesma de caminhos.RAIZ):
    não depende mais da pasta de onde o sistema foi aberto. A regra antiga
    ("cwd, se tiver config.json") existia para o desktop, que não é mais
    usado, e podia trocar a pasta de dados sem avisar.
    """
    return pathlib.Path(__file__).resolve().parents[1]


def get_base_dir():
    """Pasta raiz dos DADOS (Onco+, Temp, planilhas base, Job Diário).

    Honra ONCOPROD_BASE do .env; sem ela, cai no comportamento histórico.

    Por que existe (incidente de 31/07/2026): o projeto tem duas pastas com
    `config.json` — RESERVA (completa) e RESERVA_WEB (espelho parcial da API).
    Como esta função devolvia o cwd sempre que achava um `config.json`, a raiz
    de dados mudava conforme a pasta de onde o sistema era iniciado. Rodando de
    RESERVA_WEB, `CAMINHOS["BASE"]/Onco+` apontava para uma pasta que não
    existe lá, e a importação do MobileLink quebrava.

    É o mesmo problema que ONCOPROD_DB resolveu para o banco. Aqui vale para
    todo o resto: pastas de trabalho e planilhas base. Assim os DADOS ficam num
    lugar só, mesmo com o código duplicado em duas pastas.
    """
    base = os.environ.get("ONCOPROD_BASE", "").strip().strip('"').strip("'")
    if base:
        p = pathlib.Path(base)
        # Mesma checagem de plataforma do _resolve_db_path em database.py: um
        # caminho "C:\..." é considerado relativo fora do Windows, e vice-versa.
        _win = re.match(r'^[A-Za-z]:[\\/]', base) is not None or base.startswith('\\\\')
        _outra_plataforma = (_win and os.name != 'nt') or (base.startswith('/') and os.name == 'nt')
        if _outra_plataforma:
            logging.getLogger(__name__).warning(
                f"ONCOPROD_BASE={base!r} é caminho de outra plataforma "
                f"(os.name={os.name!r}); ignorado nesta execução.")
        elif not p.is_absolute() and not base.startswith('/'):
            # 29/10/2026: relativo vale, a partir da pasta do sistema (nunca
            # da pasta de onde o sistema foi aberto).
            rel = _dir_local() / p
            if rel.is_dir():
                return rel
            logging.getLogger(__name__).error(
                f"ONCOPROD_BASE={base!r} aponta para pasta inexistente ({rel}); "
                f"usando a pasta do sistema.")
        elif p.is_dir():
            return p
        else:
            logging.getLogger(__name__).error(
                f"ONCOPROD_BASE aponta para pasta inexistente ({base}); "
                f"usando a pasta do sistema. Corrija o .env.")
    return _dir_local()


def _load_dotenv():
    """Carrega .env se existir (sem dependencia de python-dotenv)."""
    env_path = _dir_local() / ".env"
    if not env_path.exists():
        return
    try:
        with open(env_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
    except Exception as e:
        logging.getLogger(__name__).warning(f"Aviso ao ler .env: {e}")


_load_dotenv()


def carregar_config():
    """Carrega configuracao do config.json."""
    try:
        caminho_config = get_base_dir() / "config.json"
        if caminho_config.exists():
            with open(caminho_config, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        logging.getLogger(__name__).error(f"Erro ao carregar config.json: {e}")
    return {}


def salvar_config(nova_config):
    """Salva configuracao no config.json."""
    try:
        caminho_config = get_base_dir() / "config.json"
        with open(caminho_config, "w", encoding="utf-8") as f:
            json.dump(nova_config, f, indent=4, ensure_ascii=False)
        return True
    except Exception as e:
        logging.getLogger(__name__).error(f"Erro ao salvar config.json: {e}")
        return False


def garantir_config_json(pasta=None):
    """Recria o config.json que sumiu, com a última versão que esteve no git.

    07/12/2026 (Fase 4): o config.json saiu do git — cada máquina tem o seu, e
    a tela de Configurações regrava o arquivo, o que travava a atualização
    automática (scripts/atualizar_codigo.py). Na máquina que só recebe, o
    commit que tira o arquivo do git chega pelo atualizador ANTIGO, e o git
    APAGA o config.json que estava limpo (medido em repositório de teste). O
    boot do código novo passa por aqui e recria o arquivo com o conteúdo do
    último commit em que ele existiu — o mesmo que a máquina tinha.

    Só age se o arquivo NÃO existe: config.json presente nunca é tocado. Sem
    git, sem histórico ou com JSON inválido, não cria nada e o sistema segue
    com os padrões do código, como sempre fez sem config.json. O
    config.example.json é só modelo: copiá-lo trocaria os padrões do código
    por valores fictícios.

    Devolve o commit que tirou o arquivo do git (o conteúdo é o do commit
    anterior a ele), ou None se não recriou.
    """
    import subprocess

    raiz = pathlib.Path(pasta) if pasta else _dir_local()
    alvo = raiz / "config.json"
    if alvo.exists() or not (raiz / ".git").exists():
        return None
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        r = subprocess.run(["git", "log", "-1", "--format=%H", "--diff-filter=D", "--", "config.json"],
                           cwd=raiz, capture_output=True, timeout=15, env=env)
        commit = r.stdout.decode("ascii", "replace").strip()
        if r.returncode != 0 or not commit:
            return None
        r = subprocess.run(["git", "show", f"{commit}^:config.json"],
                           cwd=raiz, capture_output=True, timeout=15, env=env)
        if r.returncode != 0:
            return None
        json.loads(r.stdout.decode("utf-8"))  # só recria JSON válido
        with open(alvo, "xb") as f:  # "x": se outro processo criou antes, não sobrescreve
            f.write(r.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    logging.getLogger(__name__).warning(
        f"config.json ausente: recriado com a última versão que esteve no git "
        f"(a de antes do commit {commit[:7]}, que o tirou).")
    return commit


garantir_config_json()
CONFIG = carregar_config()


def _env_or_config(env_key, config_path, default):
    """Retorna: variavel de ambiente > config.json > default."""
    env_val = os.environ.get(env_key)
    if env_val is not None:
        return env_val
    obj = CONFIG
    for key in config_path:
        if isinstance(obj, dict):
            obj = obj.get(key)
        else:
            obj = None
        if obj is None:
            return default
    return obj if obj is not None else default


def get_config_email():
    """Retorna configuracoes de e-mail.

    07/12/2026 (Fase 4A-2): os padrões de e-mail ficaram vazios; os reais
    moram só no config.json local (fora do git). Sem a conta ("alvo"), as
    importações do Outlook param e avisam (services/outlook_service.py)."""
    return {
        "alvo":           _env_or_config("EMAIL_ALVO",         ["email", "alvo"],           ""),
        "pasta_outlook":  _env_or_config("NOME_PASTA_OUTLOOK", ["email", "pasta_outlook"],  "Relatorios"),
        "texto_anexo":    _env_or_config("TEXTO_ANEXO",        ["email", "texto_anexo"],    "RESERVA"),
        "aba_origem":     _env_or_config("NOME_ABA_ORIGEM",    ["email", "aba_origem"],     "RELATORIO RESERVAS"),
        "email_cobranca":  _env_or_config("EMAIL_COBRANCA",     ["email", "email_cobranca"],  ""),
        "intro_cobranca":  _env_or_config("INTRO_COBRANCA",     ["email", "intro_cobranca"],
            "Prezado(a),\n\nGostaríamos de informar que constam em aberto os seguintes títulos referentes ao seu fornecimento:"),
        "rodape_cobranca": _env_or_config("RODAPE_COBRANCA",    ["email", "rodape_cobranca"],
            "Solicitamos a regularização dos valores acima o quanto antes, a fim de evitar eventuais restrições.\n\nEm caso de dúvidas, estamos à disposição.\n\nAtenciosamente,"),
    }


def get_config_auditoria():
    """Retorna configuracoes de auditoria.

    Usa `_env_or_fresh_config` (relê config.json do disco a cada chamada) em
    vez de `_env_or_config` (que lia do `CONFIG` carregado uma única vez no
    import do módulo). Sem isso, editar "Dias para Auditoria" em
    Configurações não tinha efeito nenhum até reiniciar o servidor: a
    auditoria continuava rodando com o valor antigo (ou o default de 15
    dias), silenciosamente varrendo menos e-mails do que o configurado —
    e um empenho recebido fora dessa janela menor simplesmente não aparecia
    como "faltante", mesmo sem nunca ter sido lançado.
    """
    try:
        dias = int(_env_or_fresh_config("AUDITORIA_DIAS", ["auditoria", "dias"], 15))
    except Exception:
        dias = 15
    return {"dias": max(1, min(365, dias))}


def _env_or_fresh_config(env_key, config_path, default):
    """Como `_env_or_config`, mas relê config.json DO DISCO a cada chamada em
    vez de usar o `CONFIG` carregado uma vez no import do módulo.

    Por quê: o template da Notificação Extrajudicial é editado pela tela de
    Configurações em tempo de execução (POST /api/config/), e a próxima
    notificação gerada precisa refletir a edição na hora — sem exigir
    reiniciar o servidor. `CONFIG` (variável de módulo) só é populado no
    primeiro import do processo, então usá-la aqui mostraria sempre o texto
    antigo até o próximo restart.
    """
    env_val = os.environ.get(env_key)
    if env_val is not None:
        return env_val
    obj = carregar_config()
    for key in config_path:
        if isinstance(obj, dict):
            obj = obj.get(key)
        else:
            obj = None
        if obj is None:
            return default
    return obj if obj is not None else default


# Textos fixos (fundamentação legal) do modelo de Notificação Extrajudicial.
# Cada chave corresponde a um "considerando" numerado automaticamente em
# services/notificacao_service.py. Placeholders entre chaves simples (ex.:
# {valor_total_fmt}) são substituídos na hora de gerar o documento — texto
# sem o placeholder correspondente simplesmente não recebe o dado.
_NOTIF_TEXTOS_PADRAO = {
    "item_credora": (
        "A NOTIFICANTE é credora da NOTIFICADA da importância de {valor_total_fmt} "
        "({valor_total_extenso}), oriundos de fornecimentos regularmente realizados, "
        "devidamente liquidados mediante emissão de notas fiscais e empenhos, cujos prazos "
        "de vencimento já se encontram amplamente superados, consoante demonstrativo abaixo:"
    ),
    "item_anterior_1": (
        "A NOTIFICANTE, em {data_anterior}, encaminhou Notificação Extrajudicial à "
        "NOTIFICADA, acerca do inadimplemento de valores na importância de "
        "{valor_anterior_fmt} ({valor_anterior_extenso}), oriundos de fornecimentos "
        "regularmente realizados, devidamente liquidados mediante emissão de notas fiscais "
        "e empenhos, cujos prazos de vencimento já se encontram amplamente superados."
    ),
    "item_anterior_2": (
        "Apesar da notificação formal e do transcurso de lapso temporal razoável, nenhuma "
        "medida foi adotada pela NOTIFICADA para promover a satisfação do crédito. A inércia "
        "verificada, além de injustificável, configura inadimplemento grave e continuado, em "
        "manifesta afronta às disposições legais que regem a contratação administrativa."
    ),
    "item_mora": (
        "A mora da NOTIFICADA não pode ser considerada mero descuido ou atraso ordinário. "
        "Trata-se, ao revés, de inadimplemento qualificado e reiterado, que atinge não apenas "
        "a esfera patrimonial da NOTIFICANTE, mas igualmente compromete a regularidade e a "
        "continuidade da prestação de serviços essenciais de saúde."
    ),
    "item_mapa_risco": (
        "O risco, outrora comunicado, é classificado em nível crítico, conforme o Mapa de "
        "Risco da Inadimplência — documento anexo, que demonstra que a NOTIFICADA figura "
        "entre os entes com maior índice de inadimplemento e risco de ruptura contratual."
    ),
    "item_equilibrio": (
        "Tal situação, se mantida, conduz inevitavelmente à ruptura do equilíbrio econômico "
        "financeiro contratual, princípio basilar das contratações públicas, expressamente "
        "consagrado no art. 37, inciso XXI, da CF, bem como da Lei nº 14.133/2021."
    ),
    "item_lei_14133": (
        "Nos termos do art. 137, § 2º, inciso IV, da Lei nº 14.133/2021, o contratado tem "
        "direito de extinguir a obrigação ou suspender a execução contratual quando houver "
        "atraso superior a dois meses no pagamento."
    ),
    "item_lei_8666": (
        "No mesmo sentido, o art. 78, inciso XV, da Lei nº 8.666/1993, ainda aplicável de "
        "forma subsidiária, igualmente prevê que o atraso superior a 90 (noventa) dias "
        "faculta ao contratado a suspensão do cumprimento de suas obrigações, sem qualquer "
        "penalidade, até a regularização da situação."
    ),
    "item_enunciado6_intro": (
        "Outrossim, o Enunciado 6 da I Jornada de Direito Administrativo do Conselho da "
        "Justiça Federal, descreve:"
    ),
    "item_enunciado6_citacao": (
        "O atraso superior a 90 (noventa) dias dos pagamentos devidos pela Administração "
        "Pública autoriza o contratado a suspender o cumprimento de suas obrigações até que "
        "seja normalizada a situação, mesmo sem provimento jurisdicional."
    ),
    "item_jurisprudencia_intro": (
        "Corroborando no mesmo sentido, é o entendimento da jurisprudência pátria, in verbis:"
    ),
    # Cada precedente separado por uma linha só com "---" — para adicionar ou
    # remover jurisprudência sem mexer em código, basta editar esta lista.
    "item_jurisprudencia": (
        "DIREITO ADMINISTRATIVO. APELAÇÃO CÍVEL. REMESSA NECESSÁRIA. PERDA DO OBJETO. "
        "PRELIMINAR REJEITADA. LICITAÇÃO. ATA DE REGISTRO DE PREÇOS. CONTRATO ADMINISTRATIVO. "
        "INADIMPLEMENTO DA ADMINISTRAÇÃO. ATRASO NO PAGAMENTO SUPERIOR A 90 DIAS. RESCISÃO "
        "CONTRATUAL. POSSIBILIDADE. 1. Mesmo diante do procedimento de cancelamento de forma "
        "administrativa pelo ente público, persiste o interesse na parte demandante na "
        "discussão da rescisão contratual das atas de registros públicos, bem como quanto ao "
        "pleito de abstenção de aplicação de penalidade. Preliminar de perda de objeto "
        "rejeitada. 2. Na linha da doutrina e jurisprudência, o atraso do Estado no pagamento "
        "de fornecimento de produtos licitados pela demandante por prazo superior a 90 dias, "
        "autoriza a contratada a pleitear a suspensão e a rescisão do contrato administrativo, "
        "sem que lhe sejam aplicadas penalidades. Interpretação legal - Lei nº 8.666/93. 3. A "
        "ausência de pagamento fundada na mera alegação de dificuldades financeiras "
        "enfrentadas pelo Governo, por si só não justifica o atraso do pagamento do contrato "
        "administrativo, sobretudo porque cabe a Administração Pública o ônus de concretizar "
        "os interesses públicos na gestão da coisa pública. 4. Ainda que se admita a primazia "
        "da continuidade do serviço público, tal princípio não legitima uma conduta de "
        "inadimplência do Poder Público, e no caso, não haveria que se falar prejuízos com a "
        "pretendida rescisão, na medida em que a própria Administração informa que alguns "
        "produtos objeto das atas de registros de preços já foram novamente licitadas. 5. "
        "Rejeitada a preliminar. Negado provimento ao apelo e a remessa necessária.\n"
        "(TJ-DF 20160110699173 DF 0025304-19.2016.8.07.0018, Relatora Desembargadora: Gislene "
        "Pinheiro, Data de Julgamento: 16/08/2017, 7ª Turma Cível, Data de Publicação: DJE "
        "22/08/2017)"
        "\n---\n"
        "AGRAVO DE INSTRUMENTO - DIREITO ADMINISTRATIVO - MANDADO DE SEGURANÇA - CONTRATO "
        "ADMINISTRATIVO PARA FORNECIMENTO DE MEDICAMENTOS AO MUNICÍPIO DE BELO HORIZONTE - "
        "ATRASO NO PAGAMENTO DAS NOTAS FISCAIS SUPERIOR A 90 DIAS - PRESENTES OS REQUISITOS "
        "PARA A CONCESSÃO DA ANTECIPAÇÃO DOS EFEITOS DA TUTELA - MANUTENÇÃO DA DECISÃO - "
        "RECURSO NÃO PROVIDO. É latente a probabilidade do direito de ver resguardada a "
        "suspensão do fornecimento de medicamentos por parte da agravada, até que a situação "
        "seja normalizada, com fulcro no art. 78, inciso XV da Lei 8.666/93. Da mesma forma, "
        "presente também o periculum in mora, uma vez que o indeferimento faria com que a "
        "agravada ficasse financeiramente prejudicada, tendo em vista que os valores devidos "
        "pela parte agravante são elevados. O indeferimento poderia ensejar ainda a "
        "penalização da agravada por descumprimento e consequente descadastramento do sistema "
        "de fornecedores de Belo Horizonte, o que a impediria de licitar e contratar. "
        "Presentes os requisitos essenciais à concessão da antecipação dos efeitos da tutela, "
        "na inteligência do artigo 300, do CPC/15, a manutenção da decisão agravada é medida "
        "que se impõe.\n"
        "(TJ-MG - Agravo de Instrumento: 12698021320248130000, Relator Desembargador Armando "
        "Freire, Data de Julgamento: 19/09/2024, 1ª Câmara Cível, Data de Publicação: "
        "20/09/2024)"
    ),
    "item_conclusao": (
        "Verifica-se que a mora administrativa ultrapassou os limites da razoabilidade e "
        "legalidade, caracterizando inadimplemento absoluto, que autoriza de imediato a "
        "adoção de providências de suspensão contratual e medidas judiciais."
    ),
    "item_prazo": (
        "Deste modo, com intuito de obter uma solução amigável, a NOTIFICANTE concede o "
        "prazo improrrogável de {prazo_extenso} ({prazo_dias}) dias úteis, contados do "
        "recebimento da presente, para que seja promovida a integral quitação do débito, sob "
        "pena de medidas judiciais cabíveis."
    ),
    "item_desconsiderar": (
        "Caso o referido débito já tenha sido quitado ao tempo de recebimento desta, favor "
        "desconsiderar esta notificação."
    ),
}


# Textos fixos do Ofício de Suspensão de Fornecimento — segundo modelo de
# notificação (mais direto: cita a mesma base legal, mas fixa um prazo de
# horas e lista os empenhos cujo fornecimento fica retido até o pagamento).
_SUSP_TEXTOS_PADRAO = {
    "intro": (
        "{razao_social}, pessoa jurídica de direito privado, com sede em {cidade_origem}/"
        "{uf_origem}, Endereço: {endereco}, devidamente inscrita no CNPJ nº {cnpj}, por seus "
        "procuradores legais abaixo subscritos, tendo em vista DIREITO DE PETIÇÃO previsto em "
        "Constituição Federal em seu artigo 5º, inciso XXXIV, c/c Decreto 5.450, de 31/5/2005, "
        "e, demais dispositivos legais aplicáveis à espécie, vem respeitosamente à presença de "
        "V.Sa., encaminhar a seguinte Notificação Extrajudicial, nos termos que se seguem:"
    ),
    "credora": (
        "Constam nos registros desta Notificante que, é credora desta r. Administração pública "
        "da quantia total {valor_total_fmt} ({valor_total_extenso}) valor resultante dos "
        "fornecimentos realizados para os NOTAS FISCAIS e NOTAS DE EMPENHOS baixo emitidas, "
        "subsequente aos atrasos incorridos, conforme consta:"
    ),
    "solicitacao": (
        "Com o intuito de solucionar amigável e extrajudicialmente a questão, a {razao_social_curta} "
        "solicita que efetuem imediatamente o pagamento no valor de {valor_total_fmt} "
        "({valor_total_extenso}), conforme Lei 14.133/2021, nos termos do inciso IV, § 2º, art. "
        "137, da Lei nº 14.133/2021, o contratado passa a ter o direito de extinguir, caso ocorra "
        "atraso superior a dois meses, contado da emissão da nota fiscal, dos pagamentos ou de "
        "parcelas de pagamentos devidos pela Administração, bem como, pela Lei 8666/93, art 78, "
        ":[…]XV – o atraso superior a 90 (noventa) dias dos pagamentos devidos pela Administração "
        "decorrentes de obras, serviços ou fornecimento, ou parcelas destes, já recebidos ou "
        "executados, salvo em caso de calamidade pública, grave perturbação da ordem interna ou "
        "guerra, assegurado ao contratado o direito de optar pela suspensão do cumprimento de "
        "suas obrigações até que seja normalizada a situação."
    ),
    "prazo_suspensao": (
        "Assim sendo, reforçando que, para os casos em que o atraso for acima de {dias_14133} "
        "({dias_14133_extenso}) dias para os contratos vigentes com embasamento perante a Lei "
        "14.133 e, {dias_8666} ({dias_8666_extenso}) dias, para os contratos vigentes com "
        "embasamento na lei 8.666/1993, o não atendimento da presente notificação no prazo de "
        "{prazo_horas} ({prazo_horas_extenso}) horas ensejará na propositura da competente "
        "medida judicial para o recebimento dos valores acima mencionados, sendo mantida a "
        "suspensão da entrega dos empenhos abaixo citado, ou efetue o pagamento antecipado para "
        "que esta fornecedora possa realizar a entrega:"
    ),
    "encerramento": (
        "Certos de que seremos prontamente atendidos nesse cordial pedido, desde já agradecemos "
        "a compreensão."
    ),
}


def get_config_suspensao():
    """Dados e textos do Ofício de Suspensão de Fornecimento (2º modelo de
    notificação). Compartilha razão social/CNPJ/endereço com
    get_config_notificante(); aqui só o que é específico deste modelo:
    telefone/email do rodapé, prazos (horas/dias) e o signatário que assina
    (deixado em branco por padrão — preencha com quem está autorizado a
    assinar atualmente em Configurações → Template Notificação)."""
    textos = {}
    for chave, padrao in _SUSP_TEXTOS_PADRAO.items():
        textos[chave] = _env_or_fresh_config(
            f"SUSP_TEXTO_{chave.upper()}", ["notificante", "suspensao", "textos", chave], padrao)

    def _int(env_key, path, default):
        try:
            return int(_env_or_fresh_config(env_key, path, default))
        except Exception:
            return default

    return {
        "telefone": _env_or_fresh_config(
            "SUSP_TELEFONE", ["notificante", "suspensao", "telefone"],
            "(11) 2185-3435 // 8134 // 7601 // 3431 // 3429 // 3441"),
        # Vazio por padrão desde 07/12/2026 (Fase 4A-2): o real fica no
        # config.json local; sem ele, o ofício sai sem a linha "E-mail:".
        "email": _env_or_fresh_config(
            "SUSP_EMAIL", ["notificante", "suspensao", "email"], ""),
        "signatario_nome": _env_or_fresh_config("SUSP_SIGN_NOME", ["notificante", "suspensao", "signatario_nome"], ""),
        "signatario_cargo": _env_or_fresh_config("SUSP_SIGN_CARGO", ["notificante", "suspensao", "signatario_cargo"], ""),
        "signatario_rg": _env_or_fresh_config("SUSP_SIGN_RG", ["notificante", "suspensao", "signatario_rg"], ""),
        "signatario_cpf": _env_or_fresh_config("SUSP_SIGN_CPF", ["notificante", "suspensao", "signatario_cpf"], ""),
        "dias_14133": max(1, min(365, _int("SUSP_DIAS_14133", ["notificante", "suspensao", "dias_14133"], 60))),
        "dias_8666": max(1, min(365, _int("SUSP_DIAS_8666", ["notificante", "suspensao", "dias_8666"], 90))),
        "prazo_horas": max(1, min(720, _int("SUSP_PRAZO_HORAS", ["notificante", "suspensao", "prazo_horas"], 72))),
        "textos": textos,
    }


def get_config_notificante():
    """Dados da empresa (NOTIFICANTE) + textos legais fixos usados na
    Notificação Extrajudicial (services/notificacao_service.py). Tudo
    editável via tela de Configurações → aba "Template Notificação", que
    grava em config.json (chave "notificante") — mesmo padrão de
    get_config_email(), mas lido sempre fresco do disco (ver
    `_env_or_fresh_config`) para valer imediatamente após salvar.
    """
    try:
        prazo = int(_env_or_fresh_config("NOTIF_PRAZO_DIAS_UTEIS", ["notificante", "prazo_dias_uteis"], 5))
    except Exception:
        prazo = 5

    textos = {}
    for chave, padrao in _NOTIF_TEXTOS_PADRAO.items():
        textos[chave] = _env_or_fresh_config(
            f"NOTIF_TEXTO_{chave.upper()}", ["notificante", "textos", chave], padrao)

    return {
        "razao_social": _env_or_fresh_config(
            "NOTIF_RAZAO_SOCIAL", ["notificante", "razao_social"],
            "ONCO PROD DISTRIBUIDORA DE PRODUTOS HOSPITALARES E ONCOLÓGICOS LTDA. (OncoProd)"),
        "cnpj": _env_or_fresh_config("NOTIF_CNPJ", ["notificante", "cnpj"], "04.307.650/0001-35"),
        "endereco": _env_or_fresh_config(
            "NOTIF_ENDERECO", ["notificante", "endereco"],
            "Rua Olimpíadas, nº 100, 8º andar, Vila Olímpia, CEP 04551-000"),
        "cidade_origem": _env_or_fresh_config("NOTIF_CIDADE_ORIGEM", ["notificante", "cidade_origem"], "São Paulo"),
        "uf_origem": _env_or_fresh_config("NOTIF_UF_ORIGEM", ["notificante", "uf_origem"], "SP"),
        "prazo_dias_uteis": max(1, min(90, prazo)),
        "textos": textos,
        "suspensao": get_config_suspensao(),
    }


EMAIL_ALVO         = get_config_email()["alvo"]
NOME_PASTA_OUTLOOK = get_config_email()["pasta_outlook"]
TEXTO_ANEXO        = get_config_email()["texto_anexo"]
NOME_ABA_ORIGEM    = get_config_email()["aba_origem"]
EMAIL_COBRANCA     = get_config_email()["email_cobranca"]
INTRO_COBRANCA     = get_config_email()["intro_cobranca"]
RODAPE_COBRANCA    = get_config_email()["rodape_cobranca"]
AUDITORIA_DIAS     = get_config_auditoria()["dias"]

PASTAS_AUDITORIA = CONFIG.get("pastas", {}).get("auditoria", ["Caixa de Entrada", "Inbox", "Recebimentos"])
ASSUNTOS_IGNORAR = CONFIG.get("pastas", {}).get("ignorar_assuntos", [
    "AGENDAMENTO", "PROGRAMACAO", "COTACAO", "ORCAMENTO",
    "PEDIDO DE COMPRA", "SOLICITACAO DE CERTIDOES", "ESPELHO"
])
# Sem padrão desde 07/12/2026 (Fase 4A-2): os domínios reais ficam no
# config.json local ("pastas" → "bloquear_dominios").
DOMINIOS_BLOQUEIO = CONFIG.get("pastas", {}).get("bloquear_dominios", [])

# --- CAMINHOS ---
_base_path = get_base_dir()


def resolve_path(path_str):
    """Resolve caminho relativo ou absoluto."""
    if not path_str:
        return pathlib.Path(_base_path)
    if os.path.isabs(path_str):
        return pathlib.Path(path_str)
    return pathlib.Path(os.path.join(str(_base_path), path_str))


_caminhos_cfg = CONFIG.get("caminhos", {})
CAMINHOS = {
    "BASE":        resolve_path(_caminhos_cfg.get("base", ".")),
    "TEMP":        resolve_path(_caminhos_cfg.get("temp", "./Temp")),
    "DB_RESERVA":  resolve_path(_caminhos_cfg.get("db_reserva", "./Base_Dados_Reserva.xlsx")),
    "DB_CONTRATO": resolve_path(_caminhos_cfg.get("db_contrato", "./Base_Dados_Contrato.xlsx")),
    "JOB_DIARIO":  resolve_path(_caminhos_cfg.get("job_diario", "./Job Diário")),
}

MAPA_CONSULTORES = CONFIG.get("consultores", {
    "ALYNE":   ["SP"],
    "ANA":     ["AM", "RO", "AC", "RR", "PA", "AP"],
    "CLOVES":  ["DF", "GO", "MS", "MT", "TO"],
    "DEBORAH": ["RJ", "ES", "MG"],
    "DIANE":   ["RS", "PR", "SC"],
    "JAMILLE": ["PE", "BA", "SE", "AL"],
    "LUIZ":    ["PB", "RN", "CE", "PI", "MA"],
})
