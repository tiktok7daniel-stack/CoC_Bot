"""What each training option is, when to use it and how to see that it really happens: Arabic and English side by side.

Every line describes what Clash Farmer really does (royale.bridge.training, royale.sim_session, royale.sim_train).
"""

OPTIONS = [
    ("Preset Decks",
     "ديكات جاهزة من FirstLight ومن Clash Farmer. استخدمها لو عايز ديك معروف بسرعة. بتتأكد إن الموديل بيعرف كل كروتها قبل البداية.",
     "Ready decks from FirstLight and Clash Farmer. Use one for a known deck at once. Every card is checked against the "
     "model before anything starts."),
    ("Custom Decks",
     "ديكك إنت: 8 كروت بترتيبها وشكلها (Evolution / Hero) والـ Tower Troop. بيتبعت زي ما هو لـ CRForge، من غير ديك بديل.",
     "Your own eight cards, their order and form (Evolution / Hero) and the Tower Troop. Sent to CRForge exactly as chosen, "
     "never replaced by another deck."),
    ("Base Model",
     "الموديل اللي التدريب بيبدأ منه (General, Everlight, IL...). ملفه الأصلي مبيتغيرش أبدًا؛ النسخة الجديدة بتتحفظ باسمها.",
     "The model the training starts from (General, Everlight, IL...). Its own file is never changed; the new one is saved "
     "under its own name."),
    ("Specialist Training",
     "تدريب على ديك واحد ثابت ضد خصوم كتير. استخدمه لما عايز موديل قوي بديكك. الديك مبيتغيرش طول التدريب.",
     "Training on one fixed deck against many rivals. Use it for a model that is strong with your deck. The deck never "
     "changes during the training."),
    ("Fine-Tuning",
     "تكمل تعليم موديل متدرب أصلًا بدل ما تبدأ من الصفر: أسرع بكتير ونتيجته أوضح. ده الاختيار العادي.",
     "Teaching an already trained model further instead of starting from nothing: much faster and clearer. The usual "
     "choice."),
    ("Resume Training",
     "يكمل تدريب اتوقف من آخر جولة محفوظة (الأوزان + حالة المحسِّن + سجل الخصوم). لو التدريب وقع بخطأ بيكمل لوحده من آخر جولة.",
     "Goes on with a stopped training from its last saved round (weights, optimizer state, rivals' record). After a crash "
     "it goes on by itself from its last round."),
    ("Training from Scratch",
     "نفس الشبكة من غير أي حاجة اتعلمتها. بطيء جدًا ومحتاج ساعات كتير؛ مفيد للتجربة بس.",
     "The same network with nothing it learned. Very slow and needs many hours; useful for experiments only."),
    ("Self-Play",
     "الموديل بيلعب ضد نفسه ويتعلم من الجهتين. (في صفحة Training الخصوم بيتختاروا تلقائي؛ Self-Play متاح من سطر الأوامر.)",
     "The model plays itself and learns from both sides. (The Training page uses automatic rivals; self-play is available "
     "from the command line.)"),
    ("AI VS AI",
     "موديلين بيلعبوا قدامك في نافذة CRForge (زرار Watch). ده عرض وتقييم بس، مفيش تعلم فيه.",
     "Two models play in CRForge's window (Watch). Showing and judging only: nothing is learned."),
    ("Automatic Opponents",
     "الخصوم وديكاتهم بيتختاروا لوحدهم: اللي بيكسب موديلك بيجي أكتر، ومفيش خصم بيتساب، ونسخ أقدم من موديلك بتدخل كل 5 جولات. أي خصم مش متوافق بيتشال وبيتقال ليه.",
     "Rivals and their decks are chosen by themselves: whoever beats your model comes more often, none is left out, and "
     "older versions of your model join every 5 rounds. A rival that does not fit is left out, with the reason shown."),
    ("Visual Training",
     "تشوف معركة من التدريب في نافذة CRForge (Show a training battle). التدريب بيكمل حتى لو قفلت النافذة.",
     "Watch one training battle in CRForge's window (Show a training battle). The training goes on when the window is "
     "closed."),
    ("Headless Training",
     "التدريب من غير رسم: الأسرع، وده الافتراضي. المعارك بتتلعب بنفس قواعد المحاكي بالظبط.",
     "Training with nothing drawn: the fastest, and the default. Battles follow exactly the same simulator rules."),
    ("Checkpoint",
     "نسخة محفوظة بعد كل جولة: الأوزان وملف manifest فيه الـ SHA-256 والإحصائيات. أحسن نسخة بتتحفظ لوحدها في best.",
     "A version saved after every round: the weights and a manifest with their SHA-256 and statistics. The best measured "
     "one is also kept under best."),
]

HOW_TO_TELL = (
    "إزاي تعرف إن التدريب حقيقي: «تحديثات الأوزان» بتزيد كل جولة، «القرارات» بتزيد، ملف النسخة الجديدة بيتغير الـ SHA بتاعه، "
    "ونسبة التقييم ضد الأصلي بتتقاس على خصوم وبذور ما اتدربش عليها.",
    "How to tell it really trains: the weight updates and decisions go up every round, each new version's file has a new "
    "SHA-256, and the evaluation against the original is measured on rivals and seeds it never trained on.")


def html():
    rows = "".join(f"<tr><td valign='top'><b>{name}</b></td><td valign='top' dir='rtl'>{ar}</td>"
                   f"<td valign='top'>{en}</td></tr>" for name, ar, en in OPTIONS)
    return (f"<table cellspacing='6'>{rows}</table><p dir='rtl'>{HOW_TO_TELL[0]}</p><p>{HOW_TO_TELL[1]}</p>")
