"""Clash Royale's on-screen words in the game languages autoplay supports: English, Spanish, French, German, Portuguese.

Every OCR word check between matches reads its words from here, so a game in any supported language is recognised
without a separate language setting. Words are kept FOLDED (see fold()): lower case, accents removed, 'ß' as 'ss',
'œ'/'æ' as 'oe'/'ae', no apostrophes, single spaces. The OCR often drops accents ("Kampfen" for "Kämpfen") or keeps
them, and fold() makes both read the same.

The English words stay where they always were (navigation, screen_kind, challenge_control keep their own English
patterns unchanged); the tables below hold only the other languages' words, which the checks add to their English
ones. So an English game behaves exactly as before: none of these words appear on an English screen.

Safety rules the tables keep (tested in test_multilang_ocr.py):
  * SPEND / CHOICE / SYSTEM / PENDING words only ever BLOCK a press or make the code wait, so they lean wide.
  * DISMISS / CLAIM / RESULT_OK / BATTLE words ALLOW a press, so they lean narrow: only a button's own word.
  * A free CLAIM word is never an ENTRY (paid) word, never a SPEND word, in any language, and the other way round.
  * A word that also means "accept" / "confirm" (aceptar, accepter, akzeptieren, aceitar) is a CHOICE, never a DISMISS.

The strings are the game's button and banner words as the team knows them; they could not all be checked against
captures of every language. A word that is wrong or missing fails closed: the screen is not recognised, nothing is
pressed on it, and autoplay stops with its usual message."""
from __future__ import annotations

import re
import unicodedata

SUPPORTED_LANGUAGES = ('en', 'es', 'fr', 'de', 'pt')
LANGUAGE_NAMES = {'en': 'English', 'es': 'Spanish', 'fr': 'French', 'de': 'German', 'pt': 'Portuguese'}
OTHER_LANGUAGES = SUPPORTED_LANGUAGES[1:]

# Only the supported languages' letters that NFKD leaves whole. Other letters ('ł' in the zloty sign 'zł', 'ø', ...)
# are kept as they are: the price checks read them.
_LIGATURES = str.maketrans({'ß': 'ss', 'ẞ': 'ss', 'œ': 'oe', 'Œ': 'oe', 'æ': 'ae', 'Æ': 'ae'})
_APOSTROPHES = re.compile(r"['’‘`´ʼ]")
_OPENING_MARKS = re.compile(r'[¡¿]')
_SPACE_BEFORE_MARK = re.compile(r'\s+([!?:;])')     # French typography: "Récupérer !" -> "recuperer!"


def fold(text) -> str:
    """Lower case without accents: 'Kämpfen' -> 'kampfen', 'Récupérer !' -> 'recuperer!', 'Schließen' -> 'schliessen',
    '¡Recoger!' -> 'recoger!', "D'accord" -> 'daccord'. Digits, currency signs and other punctuation are kept; letters
    of other scripts (CJK, Cyrillic, ...) are kept as they are. Whitespace collapses to single spaces."""
    text = str(text or '').translate(_LIGATURES).lower().translate(_LIGATURES)
    # NFKD splits accents off their letters (and turns full-width OCR punctuation such as '！' into '!'), but a
    # currency sign is kept whole: NFKD would turn '₨' into the letters 'rs', and the price checks need the sign.
    plain = ''.join(part for ch in text
                    for part in (ch if unicodedata.category(ch) == 'Sc' else unicodedata.normalize('NFKD', ch))
                    if not unicodedata.combining(part))
    plain = _APOSTROPHES.sub('', plain)
    plain = _OPENING_MARKS.sub('', plain)
    plain = re.sub(r'\s+', ' ', plain).strip()
    return _SPACE_BEFORE_MARK.sub(r'\1', plain)


def letters(text) -> str:
    """fold(), then letters only (any script): 'Kämpfen!' -> 'kampfen', 'Bonus diário' -> 'bonusdiario'."""
    return ''.join(ch for ch in fold(text) if ch.isalpha())


def _flat(table, languages=OTHER_LANGUAGES):
    seen = []
    for language in languages:
        for word in table.get(language, ()):
            if word not in seen:
                seen.append(word)
    return tuple(seen)


def alternation(words) -> str:
    """A regex alternation of folded phrases, longest first; a space may be read as one space or none."""
    parts = sorted({w for w in words if w}, key=len, reverse=True)
    return '|'.join(re.escape(w).replace(r'\ ', ' ?') for w in parts)


def bounded(words) -> str:
    """Whole words or phrases anywhere in a token: r'\b(?:...)\b'."""
    return r'\b(?:' + alternation(words) + r')\b'


# ---------------------------------------------------------------------------------------------------------------
# The lobby's free Battle button (navigation.localized_free_battle_button). English stays the reviewed images.
BATTLE = {
    'es': ('batalla', 'combatir'),
    'fr': ('combat', 'combattre'),
    'de': ('kampfen', 'kampf'),
    'pt': ('batalha', 'batalhar'),
}
# The already-paid challenge's Daily Bonus Battle variant (letters only, words joined).
DAILY_BONUS = {
    'es': ('bonificaciondiaria', 'bonodiario', 'bonusdiario'),
    'fr': ('bonusquotidien', 'bonusdujour', 'recompensequotidienne'),
    'de': ('tagesbonus', 'taglicherbonus'),
    'pt': ('bonusdiario', 'recompensadiaria'),
}
# Battle words of languages autoplay does NOT support (letters only). Seeing one (and nothing English or supported) on
# the free Battle button names the language problem. Short words only as the whole token (navigation).
UNSUPPORTED_BATTLE = ('battaglia', 'bitwa', 'savas', 'strijd', 'gevecht', 'strid', 'kamp', 'taistelu', 'bertarung',
                      'pertempuran', 'bertempur', 'chiendau', 'lupta', 'csata', 'bitka', 'bitva', 'bonusgiornaliero',
                      'combattimento', 'gunlukbonus', 'dagelijksebonus')

# ---------------------------------------------------------------------------------------------------------------
# Free OK-like words that close a dialog (screen_kind.DISMISS_WORD, matched as the whole token). Never a word that
# also means accept / confirm (those are CHOICE words below), and no word an English screen also shows ("super",
# "legal"), so an English game is read exactly as before.
DISMISS = {
    'es': ('vale', 'continuar', 'toca para continuar', 'toca para cerrar', 'cerrar', 'entendido', 'siguiente', 'listo',
           'hecho', 'genial', 'estupendo', 'increible'),
    'fr': ('daccord', 'continuer', 'touchez pour continuer', 'appuyez pour continuer', 'touche pour continuer',
           'fermer', 'compris', 'suivant', 'termine', 'genial'),
    'de': ('weiter', 'fortfahren', 'tippen zum fortfahren', 'zum fortfahren tippen', 'tippe zum fortfahren',
           'schliessen', 'verstanden', 'alles klar', 'fertig', 'toll', 'klasse'),
    'pt': ('continuar', 'toque para continuar', 'toque para fechar', 'fechar', 'entendi', 'proximo', 'pronto',
           'concluir', 'otimo', 'incrivel'),
}
# A free reward's Collect / Claim word (screen_kind.CLAIM_WORD, challenge_control.CLAIM_WORD; whole token).
CLAIM = {
    'es': ('recoger', 'reclamar', 'recolectar'),
    'fr': ('recuperer', 'recolter', 'reclamer', 'collecter'),
    'de': ('einsammeln', 'abholen', 'einfordern', 'beanspruchen'),
    'pt': ('coletar', 'resgatar', 'receber', 'recolher'),
}
# "now" and "rewards" around a claim word: "Recoger ahora!", "Jetzt einsammeln!", "Reclamar recompensas".
NOW = ('ahora', 'ya', 'maintenant', 'jetzt', 'agora')
REWARDS = ('recompensa', 'recompensas', 'recompense', 'recompenses', 'belohnung', 'belohnungen', 'premio', 'premios')
# A reward still waiting (challenge_control.PENDING_WORD): the claim verbs (not their done forms, which end
# differently: recogido, recupere, eingesammelt, coletado), plus "not collected" labels. Blocks any fee.
PENDING = {
    'es': ('recoger', 'reclamar', 'recolectar', 'sin recoger', 'sin reclamar', 'no reclamado', 'no reclamada'),
    'fr': ('recuperer', 'recolter', 'reclamer', 'collecter', 'non recupere', 'non reclame', 'non recuperee'),
    'de': ('einsammeln', 'abholen', 'einfordern', 'beanspruchen', 'nicht abgeholt', 'nicht eingesammelt'),
    'pt': ('coletar', 'resgatar', 'receber', 'recolher', 'nao coletado', 'nao resgatado', 'nao coletada'),
}
# A paid entry: Join / Restart / Enter / Re-enter / Retry / Confirm / Play (whole token). A fee beside one is never
# pressed by the recovery ladder; the challenge controller presses one only with the opt-in permission and this
# mode's exact fee.
ENTRY = {
    'es': ('unirse', 'unirme', 'unete', 'participar', 'entrar', 'reiniciar', 'reentrar', 'volver a entrar',
           'reintentar', 'confirmar', 'jugar', 'inscribirse', 'empezar de nuevo'),
    'fr': ('rejoindre', 'participer', 'entrer', 'recommencer', 'redemarrer', 'rejouer', 'reessayer', 'confirmer',
           'jouer', 'sinscrire', 'reprendre'),
    'de': ('beitreten', 'teilnehmen', 'mitmachen', 'eintreten', 'neustart', 'neu starten', 'erneut beitreten',
           'erneut versuchen', 'bestatigen', 'spielen', 'nochmal', 'wiederholen'),
    'pt': ('entrar', 'participar', 'reiniciar', 'recomecar', 'reentrar', 'tentar novamente', 'tentar de novo',
           'confirmar', 'jogar', 'inscrever'),
}
# The challenge's own fee button words only (challenge_control.ENTRY_WORD), mirroring its English list exactly:
# Join, Restart, Enter, Re-enter, Confirm. Not Play / Retry / Play again: a fee beside those is never pressed.
FEE_ENTRY = {
    'es': ('unirse', 'unirme', 'unete', 'participar', 'entrar', 'reiniciar', 'reentrar', 'volver a entrar',
           'confirmar', 'inscribirse', 'empezar de nuevo'),
    'fr': ('rejoindre', 'participer', 'entrer', 'recommencer', 'redemarrer', 'confirmer', 'sinscrire'),
    'de': ('beitreten', 'teilnehmen', 'mitmachen', 'eintreten', 'neustart', 'neu starten', 'erneut beitreten',
           'bestatigen'),
    'pt': ('entrar', 'participar', 'reiniciar', 'recomecar', 'reentrar', 'confirmar', 'inscrever'),
}
# Words seen only on a shop, an offer, a purchase or a top-up (screen_kind.STRONG_SPEND; whole words). Plain gem / gold
# words are not here (reward reveals name them too), like in English. Nor is a bare "especial" / "spezial": Spanish
# names the Rare card rarity "Especial", and every card reveal would stop as a shop.
SPEND = {
    'es': ('comprar', 'compra', 'compras', 'comprado', 'tienda', 'oferta', 'ofertas', 'oferta especial', 'paquete',
           'suscribirse', 'suscripcion', 'pase', 'pase royale', 'acelerar', 'omitir', 'saltar', 'desbloquear',
           'desbloquear ahora', 'obtener mas', 'consigue mas', 'no tienes suficiente', 'no tienes suficientes',
           'no hay suficiente', 'insuficiente', 'insuficientes', 'rebaja', 'rebajas', 'valor', 'gastar',
           'pagar', 'pago', 'recargar', 'recarga', 'abrir ahora'),
    'fr': ('acheter', 'achat', 'achats', 'achete', 'boutique', 'magasin', 'offre', 'offres', 'offre speciale',
           'soldes', 'sabonner', 'abonnement', 'pass', 'pass royale', 'accelerer', 'passer', 'debloquer',
           'debloquer maintenant', 'obtenir plus', 'pas assez', 'insuffisant', 'insuffisants', 'insuffisante',
           'valeur', 'depenser', 'payer', 'paiement', 'recharger', 'ouvrir maintenant'),
    'de': ('kaufen', 'kauf', 'kaufe', 'einkaufen', 'gekauft', 'angebot', 'angebote', 'sonderangebot', 'paket',
           'abonnieren', 'abonnement', 'pass', 'pass royale', 'beschleunigen', 'uberspringen', 'freischalten',
           'jetzt freischalten', 'mehr holen', 'nicht genug', 'nicht genugend', 'unzureichend',
           'spezialangebot', 'rabatt', 'wert', 'ausgeben', 'bezahlen', 'zahlung', 'aufladen', 'jetzt offnen'),
    'pt': ('comprar', 'compra', 'compras', 'comprado', 'loja', 'oferta', 'ofertas', 'oferta especial', 'pacote',
           'assinar', 'assinatura', 'passe', 'passe royale', 'acelerar', 'pular', 'desbloquear', 'desbloquear agora',
           'obter mais', 'consiga mais', 'nao tem suficiente', 'insuficiente', 'insuficientes',
           'promocao', 'valor', 'gastar', 'pagar', 'pagamento', 'recarregar', 'abrir agora'),
}
# The gold-spending card Upgrade button (whole token) and the words of its harmless "Upgrade available!" banner.
UPGRADE = {
    'es': ('mejorar',),
    'fr': ('ameliorer',),
    'de': ('verbessern', 'aufwerten', 'upgraden'),
    'pt': ('melhorar', 'aprimorar'),
}
AVAILABLE_STEMS = ('availab', 'disponib', 'disponiv', 'verfugbar')
# Gem words: a gem on the challenge page means a price or a top-up there (challenge_control.SPEND_WORD).
GEMS = ('gema', 'gemas', 'gemme', 'gemmes', 'juwel', 'juwelen')
# A confirmation or a choice: no word is pressed on such a frame (screen_kind.CHOICE_WORD; whole words).
CHOICE = {
    'es': ('cancelar', 'no', 'si', 'salir', 'abandonar', 'eliminar', 'borrar', 'quitar', 'rechazar', 'vender',
           'aceptar', 'cambiar', 'restablecer', 'seguro', 'segura', 'confirmar', 'denunciar', 'bloquear', 'expulsar',
           'cerrar sesion', 'desconectar'),
    'fr': ('annuler', 'non', 'oui', 'quitter', 'sortir', 'supprimer', 'retirer', 'refuser', 'decliner',
           'vendre', 'accepter', 'changer', 'modifier', 'reinitialiser', 'confirmer', 'signaler',
           'bloquer', 'exclure', 'expulser', 'deconnexion', 'se deconnecter', 'deconnecter'),
    'de': ('abbrechen', 'nein', 'ja', 'verlassen', 'beenden', 'loschen', 'entfernen', 'ablehnen', 'verkaufen',
           'akzeptieren', 'annehmen', 'andern', 'zurucksetzen', 'sicher', 'bestatigen', 'melden', 'blockieren',
           'rauswerfen', 'abmelden', 'trennen'),
    'pt': ('cancelar', 'nao', 'sim', 'sair', 'abandonar', 'excluir', 'apagar', 'remover', 'recusar', 'vender',
           'aceitar', 'mudar', 'alterar', 'redefinir', 'certeza', 'confirmar', 'denunciar', 'bloquear', 'expulsar',
           'desconectar'),
}
# The game's own system screens (loading, connection, update, maintenance, out of sync): only ever waited on, never a
# tap or a Back key (screen_kind.SYSTEM_WORD; whole words).
SYSTEM = {
    'es': ('cargando', 'conectando', 'conexion', 'sin conexion', 'reconectar', 'reconectando', 'error',
           'actualizar', 'actualizacion', 'actualizando', 'descargar', 'descargando', 'mantenimiento', 'servidor',
           'servidores', 'reintentar', 'desincronizado', 'sin sincronizar'),
    'fr': ('chargement', 'connexion', 'reconnexion', 'reconnecter', 'hors ligne', 'erreur', 'mise a jour',
           'mettre a jour', 'telecharger', 'telechargement', 'maintenance', 'serveur', 'serveurs', 'reessayer',
           'reseau', 'desynchronise', 'desynchronisation'),
    'de': ('wird geladen', 'ladt', 'laden', 'verbinden', 'verbindung', 'verbindet', 'netzwerk', 'offline', 'fehler',
           'aktualisieren', 'aktualisierung', 'herunterladen', 'wartung', 'wartungsarbeiten', 'server',
           'erneut versuchen', 'nicht synchron', 'synchronisierung'),
    'pt': ('carregando', 'conectando', 'conexao', 'sem conexao', 'reconectar', 'reconectando', 'rede', 'erro',
           'atualizar', 'atualizacao', 'atualizando', 'baixar', 'baixando', 'manutencao', 'servidor', 'servidores',
           'tentar novamente', 'dessincronizado', 'fora de sincronia'),
}
# Words of reward / celebration screens (screen_kind.REWARD_WORD; whole words).
REWARD = {
    'es': ('comun', 'rara', 'epica', 'legendaria', 'campeon', 'carta', 'cartas', 'nivel', 'oro', 'gemas', 'cofre',
           'insignia', 'insignias', 'maestria', 'recompensa', 'recompensas', 'desbloqueado', 'desbloqueada', 'nuevo',
           'nueva', 'estandarte', 'torre', 'tropa', 'estrella', 'estrellas', 'puntos', 'medalla', 'medallas', 'liga',
           'arena', 'trofeo', 'trofeos', 'victorias', 'desafio', 'completado', 'completada', 'evolucion', 'fragmento',
           'fragmentos'),
    'fr': ('commune', 'rare', 'epique', 'legendaire', 'champion', 'carte', 'cartes', 'niveau', 'gemmes', 'coffre',
           'badge', 'badges', 'maitrise', 'recompense', 'recompenses', 'debloque', 'debloquee', 'nouveau', 'nouvelle',
           'banniere', 'troupe', 'etoile', 'etoiles', 'points', 'medaille', 'medailles', 'ligue', 'arene',
           'trophee', 'trophees', 'victoires', 'defi', 'termine', 'evolution', 'fragment', 'fragments'),
    'de': ('gewohnlich', 'selten', 'episch', 'legendar', 'champion', 'karte', 'karten', 'level', 'stufe', 'gold',
           'juwelen', 'truhe', 'abzeichen', 'meisterschaft', 'belohnung', 'belohnungen', 'freigeschaltet', 'neu',
           'neue', 'banner', 'turm', 'truppe', 'stern', 'sterne', 'punkte', 'medaille', 'medaillen', 'liga', 'arena',
           'trophae', 'trophaen', 'herausforderung', 'abgeschlossen', 'evolution', 'splitter', 'fragmente'),
    'pt': ('comum', 'rara', 'epica', 'lendaria', 'campeao', 'carta', 'cartas', 'nivel', 'ouro', 'gemas', 'bau',
           'emblema', 'emblemas', 'maestria', 'recompensa', 'recompensas', 'desbloqueado', 'desbloqueada', 'novo',
           'nova', 'estandarte', 'torre', 'tropa', 'estrela', 'estrelas', 'pontos', 'medalha', 'medalhas', 'liga',
           'arena', 'trofeu', 'trofeus', 'vitorias', 'desafio', 'concluido', 'concluida', 'evolucao', 'fragmento',
           'fragmentos'),
}
MASTERY_STEMS = ('master', 'maestr', 'maitris', 'meisterschaft')
# The battle result screen's OK in the other languages, for the OCR fallback after the reviewed English OK images
# (navigation.Navigator._result_ok). English "OK" stays image-only. Never a Play Again word.
RESULT_OK = {
    'es': ('vale', 'continuar'),
    'fr': ('daccord', 'continuer'),
    'de': ('weiter', 'fortfahren'),
    'pt': ('continuar',),
}
PLAY_AGAIN = {
    'en': ('play again', 'rematch'),
    'es': ('jugar de nuevo', 'volver a jugar', 'revancha', 'otra vez'),
    'fr': ('rejouer', 'revanche', 'jouer encore'),
    'de': ('nochmal spielen', 'erneut spielen', 'revanche', 'noch einmal'),
    'pt': ('jogar novamente', 'jogar de novo', 'revanche', 'jogar outra vez'),
}
# The account has no clan (between_matches): the profile's clan banner and the Social tab's banner (letters only).
NO_CLAN_PROFILE = ('sinclan', 'pasdeclan', 'aucunclan', 'keinclan', 'semcla', 'nenhumcla')
NO_CLAN_SOCIAL = ('creaounete', 'uneteaunclan', 'creaunclan', 'creeourejoins', 'rejoinsunclan', 'creeunclan',
                  'erstelleodertritt', 'trittei', 'erstelleeinenclan', 'crieouentre', 'entreemumcla', 'crieumcla')
# Opponent quick-chat bubbles (emote_ui; cosmetic only), letters only -> category.
QUICK_CHAT = {
    'guau': 'wow', 'waouh': 'wow', 'uau': 'wow', 'ouah': 'wow',
    'gracias': 'thanks', 'merci': 'thanks', 'danke': 'thanks', 'obrigado': 'thanks', 'valeu': 'thanks',
    'bienjugado': 'well_played', 'bienjoue': 'well_played', 'gutgespielt': 'well_played', 'bemjogado': 'well_played',
    'buenasuerte': 'good_luck', 'bonnechance': 'good_luck', 'vielgluck': 'good_luck', 'boasorte': 'good_luck',
    'buenjuego': 'good_game', 'bonnepartie': 'good_game', 'gutesspiel': 'good_game', 'bomjogo': 'good_game',
}
# Words a pop-up's own buttons carry (between_matches.popup_title, for the log only; letters only).
POPUP_BUTTON_WORDS = ('vermas', 'verahora', 'regarder', 'voir', 'ansehen', 'jetztansehen', 'assistir', 'ver',
                      'comprar', 'acheter', 'kaufen', 'jugar', 'jouer', 'spielen', 'jogar', 'abrir', 'ouvrir',
                      'offnen', 'masinformacion', 'ensavoirplus', 'mehrerfahren', 'saibamais')


# ---- flattened views of the other languages' words, used by the checks ----
BATTLE_WORDS = _flat(BATTLE)
DAILY_BONUS_WORDS = _flat(DAILY_BONUS)
DISMISS_WORDS = _flat(DISMISS)
CLAIM_WORDS = _flat(CLAIM)
PENDING_WORDS = _flat(PENDING)
ENTRY_WORDS = _flat(ENTRY)
FEE_ENTRY_WORDS = _flat(FEE_ENTRY)
SPEND_WORDS = _flat(SPEND)
UPGRADE_WORDS = _flat(UPGRADE)
CHOICE_WORDS = _flat(CHOICE)
SYSTEM_WORDS = _flat(SYSTEM)
REWARD_WORDS = _flat(REWARD)
RESULT_OK_WORDS = _flat(RESULT_OK)
PLAY_AGAIN_WORDS = _flat(PLAY_AGAIN, SUPPORTED_LANGUAGES)

# The other languages' claim phrase, matched as the whole token: "recoger", "recoger ahora!", "jetzt einsammeln!",
# "reclamar recompensas", "Recogerahora" (joined by the OCR).
CLAIM_PATTERN = (r'(?:(?:' + alternation(NOW) + r') ?)?(?:' + alternation(CLAIM_WORDS) + r')'
                 r'(?: ?(?:' + alternation(NOW + REWARDS) + r'))?!?')
# The reward card's "Collect now!" header in the other languages: a claim word with its "now".
CARD_HEADER_PATTERN = (r'(?:(?:' + alternation(NOW) + r') ?(?:' + alternation(CLAIM_WORDS) + r')|(?:'
                       + alternation(CLAIM_WORDS) + r') ?(?:' + alternation(NOW) + r'))!?')


def language_of(word, table) -> str | None:
    """The language whose list in table holds the folded word (or letters-only word), else None."""
    folded = fold(word)
    plain = letters(word)
    for language, words in table.items():
        for candidate in words:
            if folded == candidate or plain == candidate.replace(' ', ''):
                return language
    return None
