"""The texts of the window, in English and in Portuguese.

Every text that a person sees in the GUI has a key here. ``t(key)`` gives the
text in the current language. English is the source: a key that Portuguese
does not have falls back to English, and an unknown key gives the key itself.
So a missing text never stops the program.

A text with values uses named places: ``t("status.created", name="My Map")``.
Portuguese is European Portuguese. Internal values (theme names, option
names) stay English; only their labels are translated.

To add a language: add its name to ``LANGUAGES`` and a table to ``TEXTS``
with the same keys. tests/test_i18n.py compares the tables.
"""

from __future__ import annotations

import locale
import os
import sys

# Language code -> the name of the language in that language.
LANGUAGES = {"en": "English", "pt": "Português"}

_EN = {
    # The window
    "app.title": "C&C Zero Hour — Map Maker",
    "app.name": "ZH Map Maker",
    "app.subtitle": "Skirmish maps for C&C Generals: Zero Hour",

    # Tabs
    "tab.quick": "Quick",
    "tab.options": "Options",
    "tab.describe": "Describe in words",
    "tab.shortcut": "Ctrl+Enter to generate",

    # Quick tab
    "quick.title": "A new map in one click",
    "quick.intro": (
        "The app chooses the rest at random: mountains, rivers, lakes, sea, roads and "
        "villages. Every click gives another map."
    ),
    "quick.opponents": "Opponents",
    "quick.players": "A map for {players} players",
    "quick.players_cells": "A map for {players} players, {width} x {height} cells",
    "quick.players_custom": "A map for {players} players, {width} x {height} cells (from {low} to {high})",
    "unit.cells": "cells",
    "quick.size": "Size",
    "quick.after": (
        "Then press Install to Game. The Options tab shows what was chosen: change what you "
        "want there and generate again."
    ),
    "quick.result": "This map: {summary}",

    # Options tab: the names of the rows
    "row.name": "Name",
    "row.players": "Players",
    "row.theme": "Theme",
    "row.time": "Time",
    "row.size": "Size",
    "row.layout": "Bases",
    "row.ground": "Ground",
    "row.middle": "Middle",
    "row.edge": "Map edge",
    "row.landscape": "Landscape",
    "row.features": "Features",
    "row.trees": "Trees",
    "row.supplies": "Supplies",
    "row.oil": "Oil",
    "row.seed": "Seed",

    # Options tab: hints and notes
    "hint.name_empty": "empty: {name}",
    "hint.size_cells": "{width} x {height} cells",
    "hint.size_custom": "{low} to {high} cells",
    "hint.layout_players": "2 or 4 players only",
    "hint.supplies": "docks and derricks for each player",
    "hint.seed": "another number, another variation",
    "button.new_seed": "New",
    "options.note": (
        "These options need no AI and no network. Every combination gives a map that passes "
        "the checks of the game rules."
    ),

    # The values of the choices
    "value.theme.grass": "Grass",
    "value.theme.desert": "Desert",
    "value.theme.snow": "Snow",
    "value.theme.sand": "Sand",
    "value.theme.dirt": "Dirt",
    "value.theme.rock": "Rock",
    "value.theme.mud": "Mud",
    "value.theme.urban": "Urban",
    "value.time.morning": "Morning",
    "value.time.afternoon": "Afternoon",
    "value.time.evening": "Evening",
    "value.time.night": "Night",
    "value.size.random": "Random",
    "value.size.small": "Small",
    "value.size.medium": "Medium",
    "value.size.large": "Large",
    "value.size.custom": "Custom",
    "value.layout.auto": "Auto",
    "value.layout.corners": "Corners",
    "value.layout.sides": "Sides",
    "value.layout.circle": "Circle",
    "value.ground.flat": "Flat",
    "value.ground.rolling": "Rolling",
    "value.ground.hilly": "Hilly",
    "value.middle.open": "Open",
    "value.middle.hill": "Hill",
    "value.middle.plateau": "Plateau",
    "value.middle.valley": "Valley",
    "value.middle.lake": "Lake",
    "value.middle.mountain": "Mountain",
    "value.edge.open": "Open",
    "value.edge.forest": "Forest",
    "value.edge.mountains": "Mountains",
    "value.edge.sea": "Sea",
    "value.trees.none": "None",
    "value.trees.few": "Few",
    "value.trees.some": "Some",
    "value.trees.many": "Many",
    "value.switch.mountains": "Mountains",
    "value.switch.river": "River",
    "value.switch.lakes": "Lakes",
    "value.switch.chokepoints": "Chokepoints",
    "value.switch.forests": "Forests",
    "value.switch.rocks": "Rocks",
    "value.switch.village": "Village",
    "value.switch.roads": "Roads",
    "value.switch.center_tech": "Tech building",

    # Describe tab
    "describe.label": "Describe your map",
    "describe.default": "4-player desert map with a central plateau and oil derricks",
    "describe.try": "Try:",
    "describe.example.1": "2p desert plateau with oil",
    "describe.example.2": "4p snow mountains with chokepoints",
    "describe.example.3": "8p urban sprawl",
    "describe.example.4": "2p forest chokepoints",
    "describe.api_key": "Anthropic API key (optional)",
    "describe.api_on": "● AI mode",
    "describe.api_off": "● keyword mode (no API key)",
    "button.save": "Save",
    "describe.note": (
        "Without a key, the app reads keywords in the description and sets the options with "
        "them: players, theme, size, hills, plateau, chokepoints, valley, forest, rocks, village, "
        "oil, river, lake, mountains, island. With a key, Claude designs the map from the description."
    ),

    # Preview and info panel
    "preview.title": "Preview",
    "preview.empty": "The map preview\nappears here\nafter Generate Map",
    "legend.start": "start",
    "legend.supply": "supply dock",
    "legend.tech": "tech",
    "info.empty.title": "No map yet.",
    "info.empty.body": "Press Generate Map. The app checks each map against the rules of the game.",
    "info.players": "{players} players, {width} x {height} cells",
    "info.errors": "✗ {count} errors: the game may reject it",
    "info.warnings": "✓ valid, with {count} warnings",
    "info.valid": "✓ valid: the game rule checks pass",
    "info.repair": "repair: {text}",
    "repair.0": "cut ramps from each base to the map centre and to the supply docks",
    "repair.1": "made the walls and hills into low slopes that units can cross, and took the water away",
    "repair.2": "removed the terrain features that block the bases",
    "repair.3": "used flat terrain",
    "info.note": "note: {text}",
    "info.more": "and {count} more",
    "info.computer": "✓ computer player: {links} links, {areas} areas",
    "info.objects": "Objects ({count})",
    "category.buildings": "Buildings and props",
    "category.roads": "Roads and bridges",
    "category.docks": "Supply docks",
    "category.piles": "Supply piles",
    "category.tech": "Tech buildings",
    "category.nature": "Trees, bushes and rocks",

    # Footer
    "footer.folder": "Zero Hour maps folder:",
    "footer.detecting": "Detecting…",
    "footer.not_found": "not found",
    "button.change": "Change…",
    "button.generate": "Generate Map",
    "button.generating": "Generating…",
    "button.install": "Install to Game",
    "button.save_as": "Save As…",

    # Status line
    "status.ready": "Ready",
    "status.options_changed": "Options changed. Press Generate Map.",
    "status.api_saved": "API key saved",
    "status.api_not_saved": "Key not saved; it is used until you close the program",
    "status.creating": "Creating map…",
    "status.creating_time": "Creating map… {seconds} s",
    "status.created": "Created '{name}'",
    "status.error": "Error: {error}",
    "status.installed": "Installed to {folder}",
    "status.saved": "Saved to {path}",

    # Message boxes and folder choosers
    "dialog.empty.title": "Empty",
    "dialog.empty.body": "Please describe the map you want to create.",
    "dialog.error.title": "Generation Error",
    "dialog.no_folder.title": "Maps Folder Not Found",
    "dialog.no_folder.body": "Could not auto-detect the game's maps folder.\n\nBrowse for it?",
    "dialog.replace.title": "Replace the map?",
    "dialog.replace.body": "The maps folder already has a map named {name}. Replace it?",
    "dialog.installed.title": "Installed!",
    "dialog.installed.body": (
        "Map '{name}' has been installed.\n\nLocation: {path}\n\n"
        "Launch the game and look for it in Skirmish!"
    ),
    "dialog.install_error.title": "Install Error",
    "dialog.folder.title": "Select Zero Hour Maps Folder",
    "dialog.save.title": "Save Map To…",

    # What the checks of the game rules found, by the code of the issue. The
    # English window shows the full message of the validator instead.
    "issue.reach-start": "Ground units have no way over land between two start positions.",
    "issue.reach-supply": "Ground units cannot reach some supply sources over land.",
    "issue.start-cliff": "A start position has blocked cells next to it.",
    "issue.start-water": "A start position has water next to it.",
    "issue.start-slope": "The ground at a start position is not flat.",
    "issue.start-count": "The map has fewer than 2 start positions.",
    "issue.start-gap": "The numbers of the start positions have a gap.",
    "issue.start-outside": "A start position lies outside the playable area.",
    "issue.supply": "The map has no supply dock and no supply pile.",
    "issue.ai-path": "A path for the computer player is missing.",
    "issue.ai-area": "An area for the computer player is missing.",
    "issue.object-unknown": "The map uses an object name that real maps do not use.",
    "issue.object-outside": "An object lies outside the map.",
    "issue.texture-unknown": "The map uses a texture name that real maps do not use.",
    "issue.road-unknown": "A road has a name that real maps do not use.",
    "issue.road-pair": "A road point has no partner.",
    "issue.bridge-pair": "A bridge point has no partner.",

    # Why a description did not become a map, by the code of the error
    # (ai_generator.ERROR_TEXTS holds the same English texts).
    "error.description-empty": "The description is empty.",
    "error.description-long": "The description has {count} characters. Use {limit} or fewer.",
    "error.sdk-missing": "The anthropic package is not installed. Install it with: pip install anthropic",
    "error.sdk-old": "The anthropic package is too old. Update it with: pip install -U anthropic",
    "error.api-key": "The API key is not valid.",
    "error.api-model-denied": "The API key cannot use the model {model}.",
    "error.api-model-unknown": "The model {model} does not exist.",
    "error.api-rate": "The API rate limit is reached. Try again in a minute.",
    "error.api-status": "The API returned error {status}: {message}",
    "error.api-network": "No connection to the Anthropic API. Check the network.",
    "error.model-refused": "The model declined this description. Describe the map in other words.",
    "error.model-cut": "The answer of the model was cut off. Use a shorter description.",
    "error.model-answer": "The model did not answer with a map spec.",
    "error.unknown": "The map could not be made ({error}).",
}

_PT = {
    # A janela
    "app.title": "C&C Zero Hour — Criador de Mapas",
    "app.name": "ZH Map Maker",
    "app.subtitle": "Mapas de escaramuça para o C&C Generals: Zero Hour",

    # Separadores
    "tab.quick": "Rápido",
    "tab.options": "Opções",
    "tab.describe": "Descrever por palavras",
    "tab.shortcut": "Ctrl+Enter para gerar",

    # Separador Rápido
    "quick.title": "Um mapa novo num clique",
    "quick.intro": (
        "A aplicação escolhe o resto ao acaso: montanhas, rios, lagos, mar, estradas e "
        "aldeias. Cada clique dá um mapa diferente."
    ),
    "quick.opponents": "Adversários",
    "quick.players": "Um mapa para {players} jogadores",
    "quick.players_cells": "Um mapa para {players} jogadores, {width} x {height} células",
    "quick.players_custom": "Um mapa para {players} jogadores, {width} x {height} células (de {low} a {high})",
    "unit.cells": "células",
    "quick.size": "Tamanho",
    "quick.after": (
        "Depois prima Instalar no jogo. O separador Opções mostra o que foi escolhido: altere "
        "aí o que quiser e gere de novo."
    ),
    "quick.result": "Este mapa: {summary}",

    # Separador Opções: os nomes das linhas
    "row.name": "Nome",
    "row.players": "Jogadores",
    "row.theme": "Tema",
    "row.time": "Hora",
    "row.size": "Tamanho",
    "row.layout": "Bases",
    "row.ground": "Terreno",
    "row.middle": "Centro",
    "row.edge": "Margem",
    "row.landscape": "Paisagem",
    "row.features": "Extras",
    "row.trees": "Árvores",
    "row.supplies": "Docas",
    "row.oil": "Petróleo",
    "row.seed": "Semente",

    # Separador Opções: dicas e notas
    "hint.name_empty": "vazio: {name}",
    "hint.size_cells": "{width} x {height} células",
    "hint.size_custom": "de {low} a {high}",
    "hint.layout_players": "só com 2 ou 4 jogadores",
    "hint.supplies": "docas e torres por jogador",
    "hint.seed": "outro número, outra variação",
    "button.new_seed": "Nova",
    "options.note": (
        "Estas opções não precisam de IA nem de rede. Todas as combinações dão um mapa que "
        "cumpre as regras do jogo."
    ),

    # Os valores das escolhas
    "value.theme.grass": "Relva",
    "value.theme.desert": "Deserto",
    "value.theme.snow": "Neve",
    "value.theme.sand": "Areia",
    "value.theme.dirt": "Terra",
    "value.theme.rock": "Rocha",
    "value.theme.mud": "Lama",
    "value.theme.urban": "Urbano",
    "value.time.morning": "Manhã",
    "value.time.afternoon": "Tarde",
    "value.time.evening": "Entardecer",
    "value.time.night": "Noite",
    "value.size.random": "Aleatório",
    "value.size.small": "Pequeno",
    "value.size.medium": "Médio",
    "value.size.large": "Grande",
    "value.size.custom": "Personalizado",
    "value.layout.auto": "Auto",
    "value.layout.corners": "Cantos",
    "value.layout.sides": "Lados",
    "value.layout.circle": "Círculo",
    "value.ground.flat": "Plano",
    "value.ground.rolling": "Ondulado",
    "value.ground.hilly": "Acidentado",
    "value.middle.open": "Aberto",
    "value.middle.hill": "Colina",
    "value.middle.plateau": "Planalto",
    "value.middle.valley": "Vale",
    "value.middle.lake": "Lago",
    "value.middle.mountain": "Montanha",
    "value.edge.open": "Aberta",
    "value.edge.forest": "Floresta",
    "value.edge.mountains": "Montanhas",
    "value.edge.sea": "Mar",
    "value.trees.none": "Nenhumas",
    "value.trees.few": "Poucas",
    "value.trees.some": "Algumas",
    "value.trees.many": "Muitas",
    "value.switch.mountains": "Montanhas",
    "value.switch.river": "Rio",
    "value.switch.lakes": "Lagos",
    "value.switch.chokepoints": "Passagens estreitas",
    "value.switch.forests": "Florestas",
    "value.switch.rocks": "Rochas",
    "value.switch.village": "Aldeia",
    "value.switch.roads": "Estradas",
    "value.switch.center_tech": "Edifício tecnológico",

    # Separador Descrever. O leitor de palavras-chave conhece palavras
    # portuguesas: cada exemplo dá as mesmas opções que o exemplo em inglês.
    "describe.label": "Descreva o seu mapa",
    "describe.default": "Deserto com planalto central para 4 jogadores e torres de petróleo",
    "describe.try": "Experimente:",
    "describe.example.1": "2p deserto com planalto e petróleo",
    "describe.example.2": "4p neve com montanhas e desfiladeiros",
    "describe.example.3": "8p zona urbana",
    "describe.example.4": "2p floresta com desfiladeiros",
    "describe.api_key": "Chave da API da Anthropic (opcional)",
    "describe.api_on": "● modo IA",
    "describe.api_off": "● modo de palavras-chave (sem chave)",
    "button.save": "Guardar",
    "describe.note": (
        "Sem chave, a aplicação lê palavras-chave na descrição e define as opções com elas: "
        "jogadores, tema, tamanho, colinas, planalto, desfiladeiros, vale, floresta, rochas, "
        "aldeia, petróleo, rio, lago, montanhas, ilha. Com uma chave, o Claude desenha o mapa "
        "a partir da descrição."
    ),

    # Pré-visualização e painel de informação
    "preview.title": "Pré-visualização",
    "preview.empty": "A pré-visualização\ndo mapa aparece aqui\ndepois de Gerar mapa",
    "legend.start": "início",
    "legend.supply": "doca",
    "legend.tech": "tech",
    "info.empty.title": "Ainda não há mapa.",
    "info.empty.body": "Prima Gerar mapa. A aplicação verifica cada mapa com as regras do jogo.",
    "info.players": "{players} jogadores, {width} x {height} células",
    "info.errors": "✗ {count} erros: o jogo pode rejeitá-lo",
    "info.warnings": "✓ válido, com {count} avisos",
    "info.valid": "✓ válido: cumpre as regras do jogo",
    "info.repair": "reparação: {text}",
    "repair.0": "abriu rampas de cada base até ao centro do mapa e até às docas de abastecimento",
    "repair.1": "transformou as muralhas e as colinas em declives suaves que as unidades atravessam, e retirou a água",
    "repair.2": "retirou os elementos do terreno que bloqueavam as bases",
    "repair.3": "usou terreno plano",
    "info.note": "nota: {text}",
    "info.more": "e mais {count}",
    "info.computer": "✓ computador: {links} ligações, {areas} áreas",
    "info.objects": "Objetos ({count})",
    "category.buildings": "Edifícios e adereços",
    "category.roads": "Estradas e pontes",
    "category.docks": "Docas de abastecimento",
    "category.piles": "Pilhas de abastecimento",
    "category.tech": "Edifícios tecnológicos",
    "category.nature": "Árvores, arbustos e rochas",

    # Rodapé
    "footer.folder": "Pasta de mapas do Zero Hour:",
    "footer.detecting": "A detetar…",
    "footer.not_found": "não encontrada",
    "button.change": "Alterar…",
    "button.generate": "Gerar mapa",
    "button.generating": "A gerar…",
    "button.install": "Instalar no jogo",
    "button.save_as": "Guardar como…",

    # Linha de estado
    "status.ready": "Pronto",
    "status.options_changed": "Opções alteradas. Prima Gerar mapa.",
    "status.api_saved": "Chave da API guardada",
    "status.api_not_saved": "Chave não guardada; é usada até fechar o programa",
    "status.creating": "A criar o mapa…",
    "status.creating_time": "A criar o mapa… {seconds} s",
    "status.created": "Mapa '{name}' criado",
    "status.error": "Erro: {error}",
    "status.installed": "Instalado em {folder}",
    "status.saved": "Guardado em {path}",

    # Caixas de mensagem e escolha de pastas
    "dialog.empty.title": "Descrição vazia",
    "dialog.empty.body": "Descreva o mapa que quer criar.",
    "dialog.error.title": "Erro ao gerar o mapa",
    "dialog.no_folder.title": "Pasta de mapas não encontrada",
    "dialog.no_folder.body": "Não foi possível encontrar a pasta de mapas do jogo.\n\nQuer procurá-la?",
    "dialog.replace.title": "Substituir o mapa?",
    "dialog.replace.body": "A pasta de mapas já tem um mapa chamado {name}. Substituir?",
    "dialog.installed.title": "Instalado!",
    "dialog.installed.body": (
        "O mapa '{name}' foi instalado.\n\nLocalização: {path}\n\n"
        "Abra o jogo e procure-o em Skirmish (Escaramuça)!"
    ),
    "dialog.install_error.title": "Erro ao instalar",
    "dialog.folder.title": "Escolher a pasta de mapas do Zero Hour",
    "dialog.save.title": "Guardar o mapa em…",

    # O que as verificações das regras do jogo encontraram, pelo código.
    "issue.reach-start": "As unidades terrestres não têm caminho por terra entre duas posições iniciais.",
    "issue.reach-supply": "As unidades terrestres não chegam por terra a algumas fontes de abastecimento.",
    "issue.start-cliff": "Uma posição inicial tem células bloqueadas ao lado.",
    "issue.start-water": "Uma posição inicial tem água ao lado.",
    "issue.start-slope": "O terreno numa posição inicial não é plano.",
    "issue.start-count": "O mapa tem menos de 2 posições iniciais.",
    "issue.start-gap": "A numeração das posições iniciais tem uma falha.",
    "issue.start-outside": "Uma posição inicial está fora da área de jogo.",
    "issue.supply": "O mapa não tem docas nem pilhas de abastecimento.",
    "issue.ai-path": "Falta um caminho para o jogador do computador.",
    "issue.ai-area": "Falta uma área para o jogador do computador.",
    "issue.object-unknown": "O mapa usa um nome de objeto que os mapas reais não usam.",
    "issue.object-outside": "Um objeto está fora do mapa.",
    "issue.texture-unknown": "O mapa usa um nome de textura que os mapas reais não usam.",
    "issue.road-unknown": "Uma estrada tem um nome que os mapas reais não usam.",
    "issue.road-pair": "Um ponto de estrada não tem par.",
    "issue.bridge-pair": "Um ponto de ponte não tem par.",

    # Porque é que uma descrição não deu um mapa, pelo código do erro.
    "error.description-empty": "A descrição está vazia.",
    "error.description-long": "A descrição tem {count} caracteres. Use {limit} ou menos.",
    "error.sdk-missing": "O pacote anthropic não está instalado. Instale-o com: pip install anthropic",
    "error.sdk-old": "O pacote anthropic é demasiado antigo. Atualize-o com: pip install -U anthropic",
    "error.api-key": "A chave da API não é válida.",
    "error.api-model-denied": "A chave da API não pode usar o modelo {model}.",
    "error.api-model-unknown": "O modelo {model} não existe.",
    "error.api-rate": "Foi atingido o limite de pedidos da API. Tente de novo dentro de um minuto.",
    "error.api-status": "A API devolveu o erro {status}: {message}",
    "error.api-network": "Sem ligação à API da Anthropic. Verifique a ligação à Internet.",
    "error.model-refused": "O modelo recusou esta descrição. Descreva o mapa por outras palavras.",
    "error.model-cut": "A resposta do modelo ficou cortada. Use uma descrição mais curta.",
    "error.model-answer": "O modelo não respondeu com uma especificação de mapa.",
    "error.unknown": "Não foi possível criar o mapa ({error}).",
}

# Language code -> key -> text. English has every key.
TEXTS = {"en": _EN, "pt": _PT}

_language = "en"


def set_language(code: object) -> str:
    """Choose the language of ``t``. An unknown code gives English. Returns the language in use."""
    global _language
    _language = code if isinstance(code, str) and code in TEXTS else "en"
    return _language


def get_language() -> str:
    """The code of the current language."""
    return _language


def has_text(key: str) -> bool:
    """Is there a text for this key?"""
    return key in _EN


def t(key: str, **values: object) -> str:
    """The text for a key in the current language, with the values put in.

    A key that the language does not have gives the English text. An unknown
    key gives the key. A text whose values do not fit comes back as it is:
    this function does not raise.
    """
    text = TEXTS[_language].get(key)
    if text is None:
        text = _EN.get(key, key)
    if values:
        try:
            return text.format(**values)
        except (KeyError, IndexError, ValueError):
            return text
    return text


def _os_locale() -> str:
    """The language of the operating system, such as "pt_PT". Empty if not known."""
    if sys.platform == "win32":
        try:
            import ctypes

            # The language of the Windows menus of this person.
            code = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            name = locale.windows_locale.get(code)
            if name:
                return name
            if code & 0x3FF == 0x16:      # the primary language is Portuguese
                return "pt"
        except Exception:
            pass
    for variable in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        value = os.environ.get(variable)
        if value and value not in ("C", "POSIX"):
            return value
    try:
        return locale.getlocale()[0] or ""
    except Exception:
        return ""


def default_language() -> str:
    """The language for a person who has not chosen one: from the operating system.

    Portuguese for a Portuguese system, English for every other system.
    This function does not raise.
    """
    try:
        name = str(_os_locale() or "").lower()
    except Exception:
        return "en"
    return "pt" if name.startswith(("pt", "portuguese")) else "en"
