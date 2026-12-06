"""
Arabic / English strings. The bulk comes from i18n_data.json (the same texts the bot always used,
emoji-free); the v4 interface adds its own keys in EXTRA. tr() falls back ar -> en -> key.
Log lines are translated with the same regex rules the bot's log viewer used.
"""
import json, re
from pathlib import Path

_DATA = json.loads((Path(__file__).resolve().parent / "i18n_data.json").read_text(encoding="utf-8"))

EXTRA = {
    "ar": {
        "rm_readonly": "الموديل المختار للتحليل بس. افتح مدير الموديلات لتشغيله.",
        "rm_mumu_live": "MuMu · لايف",
        "ml_title": "بيلعب دلوقتي",
        "ml_device": "المحاكي",
        "ml_connected": "متوصل وبيبعت صور",
        "ml_quiet": "مفيش صور من الموديل دلوقتي",
        "ml_mode_play": "بيلعب بجد",
        "ml_mode_dry": "تجربة بدون ضغط",
        "ml_mode_watch": "بيتفرج بس",
        "ml_battle_yes": "في ماتش",
        "ml_battle_no": "مش في ماتش · مستني",
        "ml_battle_unknown": "لسه بيدور على الماتش",
        "ml_timer": "الوقت",
        "ml_confidence": "صور الماتش اللي اتقرت",
        "ml_latency": "زمن القرار",
        "ml_frames": "صورة",
        "ml_waiting": "مستني",
        "ml_proposed": "اقتراحات",
        "ml_rejected": "اترفضت",
        "ml_simulated": "تجربة",
        "ml_played": "اتلعبت",
        "ml_top_rejections": "أكتر أسباب الرفض",
        "ml_kind_proposed": "اقتراح",
        "ml_kind_rejected": "اترفض",
        "ml_kind_simulated": "تجربة",
        "ml_kind_played": "اتلعب",
        "rm_visible_hand": "الكروت المرصودة المطابقة {count}/4 · الدِك الكامل غير متحقق",
        "rm_hand_outside": "كروت مرصودة خارج التشكيلة",
        "rm_live_unavailable": "الموديل أو الجهاز المحدد لا يدعم التحليل المباشر حاليًا. راجع مصدر الرؤية.",
        "su_mumu_advanced": "إعدادات MuMu المتقدمة",
        "rm_mumu_link": "اربط حساب Royale بنسخة MuMu من الإعدادات.",
        "su_err_no_royale": "Clash Royale الرسمية مش متثبّتة على نسخة MuMu دي.",
        "su_err_failed_game": "المحاكي ما قدرش يفتح Clash Royale.",
        "su_failed_game": "فتح Clash Royale ما تمّش.",
        "rm_state_ready": "جاهز",
        "rm_state_experimental": "تجريبي",
        "rm_crbot_plays": "خلّي CR-Bot يلعب الماتش بنفسه",
        "rm_crbot_plays_tip": "بيلعب على نفس جهاز Live (MuMu أو الموبايل) · بيتحقق من الإلكسير والكارت والمكان وعمر الصورة قبل كل لعبة · اقفله في أي وقت عشان يوقف اللعب فورًا · بيشتغل من أول Start",
        "rm_crbot_no_input": "CR-Bot مش هيقدر يلعب",
        "rm_crbot_dry": "تجربة من غير لمس",
        "rm_autoplay": "ابدأ اللعب",
        "rm_play_stop": "وقف",
        "rm_advanced": "إعدادات متقدمة",
        "ep_title": "اختار المحاكي اللي هتلعب عليه",
        "ep_sub": "دي كل نسخ المحاكيات اللي على جهازك. اختار النسخة اللي فيها Clash Royale، والموديل هيلعب عليها هي بس: الصورة والذكاء الاصطناعي والضغطات.",
        "ep_searching": "بدوّر على المحاكيات…",
        "ep_found": "لقيت {n} نسخة",
        "ep_none": "مفيش محاكي متسطب. سطّب LDPlayer أو MuMu أو BlueStacks وشغّله، وبعدين دوس بحث تاني.",
        "ep_refresh": "بحث تاني", "ep_cancel": "إلغاء", "ep_start": "ابدأ على ده",
        "ep_running": "شغال", "ep_stopped": "مقفول (هيشتغل لوحده)", "ep_no_adb": "ADB مش متوصل",
        "ep_game_open": "اللعبة مفتوحة", "ep_game_installed": "اللعبة متسطبة", "ep_no_game": "Clash Royale مش متسطبة",
        "ep_linked": "مربوط بحسابك",
        "rm_autoplay_tip": "اقف في الشاشة الرئيسية (Battle) ودوس: بيفتح القايمة ← Training Camp ← الموديل بيلعب الماتش ← OK ← ويعيد · من غير كؤوس ولا جواهر · Stop أو F9 (حتى واللعبة قدامك) بيوقف كل حاجة",
        "rm_autoplay_battles": "ماتش",
        "rm_autoplay_training": "تدريب (Training Camp)",
        "rm_emu_link": "اربط الحساب بنسخة {emulator} بتاعته من الإعداد (Setup)",
        "rm_emu_live": "{emulator} · لايف",
        "ra_preview": "معاينة الشاشة",
        "ra_preview_tip": "يعرض صورة المحاكي بس، من غير ذكاء اصطناعي ومن غير أي ضغط. الذكاء الاصطناعي بيشتغل لما تدوس ابدأ.",
        "ra_idle": "مستني… مفيش حاجة شغالة. اختار الموديل ودوس ابدأ، وساعتها اللايف والذكاء الاصطناعي يشتغلوا.",
        "rm_autoplay_ladder": "ضد ناس (Battle)",
        "rm_autoplay_mode_tip": "تدريب: ضد بوت اللعبة من غير كؤوس · ضد ناس: Battle عادي والكؤوس بتتحسب",
        "rm_autoplay_wrong_deck": "التشكيلة اللي في اللعبة مش تشكيلة الموديل",
        "rm_autoplay_starting": "بنشغّل الموديل والموبايل…",
        "rm_autoplay_restart": "اوقف التحليل الشغال (Stop) ودوس «العب أوتوماتيك» تاني",
        "rm_autoplay_no_device": "مافيش جهاز Live يقدر يلمس: اختار CR-Bot و Live على MuMu أو الموبايل",
        "rm_crbot_dry_tip": "بيحسب كل لعبة ويرسم مكان الكارت والمكان اللي هيحطه فيه على صورة Live، من غير ما يلمس الشاشة · شاشة 20:9 بتفضل كده لحد ما نتأكد من صورك",
        "rm_state_incompatible": "غير متوافق",
        "rm_state_needs_files": "يحتاج ملفات",
        "rm_recorded_deck": "التشكيلة الموثقة في التسجيل",
        "rm_account_deck": "تشكيلة الحساب الحالية",
        "rm_training_backend": "تدريب Board ONNX · محاكي ClashRoyaleEnv C++",
        "rm_training_unsupported": "المحاكي مقدرش يحمّل الكروت التمانية من التشكيلة زي ما هي",
        "rm_title": "مدير الموديلات", "rm_model": "الموديل", "rm_checkpoint": "الوزن",
        "rm_deck": "التشكيلة", "rm_device": "الجهاز", "rm_input": "مصدر الرؤية",
        "rm_everlight_review": "سجل مراجع بتأخير ٢٠ تيك وحالة الأوامر المعلقة · قراءة فقط",
        "rm_reviewed": "يتطلب سجل V4 مراجع · توافق الدِك من السجل · قراءة فقط",
        "rm_review_file": "اختار سجل FirstLight المراجع", "rm_last_proposal": "آخر اقتراح",
        "rm_clip": "تسجيل", "rm_recording_only": "تسجيل فقط · لا يدعم Live حاليًا", "rm_usb": "هاتف USB · قراءة فقط",
        "ra_auto": "تلقائي", "rm_evolution": "Evolution", "rm_hero": "Hero",
        "rm_evolution_hero": "Evolution + Hero", "rm_average_elixir": "متوسط الإكسير {value:.1f}",
        "rm_deck_sim": "دِك للمحاكاة · توافق اللعب غير متحقق",
        "rm_deck_review": "دِك من السجل المراجع · تحليل فقط",
        "rm_deck_profile": "دِك مطابق لملف الموديل · توافق اللعب غير متحقق",
        "rm_engine_idle": "لا يوجد تحليل شغّال في مدير الموديلات",
        "rm_engine_pending": "{name} · في انتظار استدلال فعلي",
        "rm_engine_active": "محرك التحليل الشغّال · {name} · {device}",
        "ra_device_source": "جهاز Clash Royale", "ra_phone_refresh": "تحديث الجهاز",
        "ra_device_usb": "هاتف Android (USB)", "ra_device_wifi": "هاتف Android (Wi-Fi)",
        "ra_phone_status": "حالة الهاتف", "ra_phone_authorized": "متصل ومصرّح لـADB",
        "ra_phone_unauthorized": "افتح قفل الهاتف ووافق على رسالة USB debugging.",
        "ra_phone_portrait": "رأسي", "ra_phone_landscape": "أفقي",
        "ra_phone_quality": "جودة بث الهاتف", "ra_phone_reduced": "دقة أقل", "ra_phone_native": "الدقة الأصلية",
        "ra_phone_fps": "معدل بث الهاتف", "ra_phone_overlays": "مربعات الكشف على الهاتف",
        "ra_live_source": "مصدر Live", "ra_usb_device": "هاتف Android",
        "ra_usb_device_sub": "الأجهزة اللي سمحت بـADB", "ra_usb_auto": "اختيار تلقائي لو فيه جهاز واحد",
        "ra_wifi": "هاتف Wi-Fi · قراءة فقط", "ra_wifi_pair": "اقتران Wi-Fi",
        "ra_wifi_pair_sub": "اكتب عنوان ومنفذ الاقتران والرمز المؤقت من Wireless debugging.",
        "ra_wifi_paired": "تم الاقتران. اختار الهاتف من القائمة بعد ظهوره.",
        "rm_pick_clip": "اختار تسجيل", "rm_pick_evidence": "اختار وسوم مراجَعة",
        "rm_start": "ابدأ التحليل", "rm_stop": "أوقف التحليل",
        "rm_starting": "بنحمّل الموديل…", "rm_stopping": "بنوقّف التحليل…", "rm_stopped": "التحليل اتوقف", "rm_estop_done": "إيقاف طوارئ (F9): مفيش ولا لمسة تانية، والتحليل والماتشات وقفوا",
        "rm_failed": "تشغيل المحرك فشل", "rm_missing": "ملف الوزن المحلي ناقص",
        "rm_checkpoint_only": "الوزن موجود · مسار التشغيل داخل Clash Farmer لسه محتاج تحقق",
        "rm_sim": "محاكي C++", "rm_sim_only": "معاينة Board ONNX ضد النسخة الأصلية داخل المحاكي",
        "rm_base_forms": "الكروت العادية فقط · Evolution وHero غير مدعومين · تحليل من غير إدخال للعبة",
        "rc_title": "كتالوج التشكيلات", "rc_search": "ابحث باسم التشكيلة أو الكارت",
        "rc_state": "حالة التشكيلة", "rc_prev": "السابق", "rc_next": "التالي",
        "rc_loading": "بنحمّل…", "rc_empty": "مفيش تشكيلات بالبحث ده",
        "rc_unavailable": "كتالوج التشكيلات مش متاح دلوقتي", "rc_choose": "اختار تشكيلة من القائمة",
        "rc_games": "مباراة", "rc_slot": "خانة التشكيلة", "rc_slot_current": "الخانة النشطة",
        "rc_select": "احفظ وافتح النسخ في اللعبة", "rc_clear": "امسح الاختيار",
        "rc_none": "مفيش تشكيلة محفوظة من الكتالوج.",
        "rc_pending": "الاختيار محفوظ. هيتراجع عند تشغيل البوت.",
        "rc_checking": "بنتأكد من التشكيلة المختارة.",
        "rc_ready": "التشكيلة اتأكدت من الـAPI.",
        "rc_stop_first": "أوقف البوت الأول عشان تغيّر الاختيار.",
        "rc_invalid_slot": "رقم الخانة لازم يكون من 0 إلى 10.",
        "rc_unknown_deck": "التشكيلة المختارة مش موجودة في الكتالوج.",
        "rc_unsupported_cards": "التشكيلة فيها كارت لسه البوت مش قادر يتعرّف عليه. اللعب هيفضل متوقف لو اخترتها.",
        "rc_arena_vision_unverified": "رصد أحد كروت التشكيلة في الملعب لسه غير متحقق. البوت هيستنى قبل بدء المباراة.",
        "rc_unknown_card_ids": "معرفات بعض الكروت مش متاحة.",
        "rc_forms_known": "البوت هيتحقق من الكروت والـEvolution والـHero قبل أول مباراة.",
        "rc_forms_unknown": "الأرشيف بيثبت الكروت التمانية. أشكال الـEvolution والـHero غير مسجلة.",
        "rc_forms_unavailable": "أحد أشكال Evolution أو Hero المطلوبة مش مفتوح في الحساب.",
        "rc_cards_not_owned": "فيه كروت من التشكيلة مش موجودة في حسابك.",
        "rc_verification_api": "اتأكد من ربط التاج ومفتاح Clash Royale API. اللعب مستني التحقق.",
        "rc_copy_failed": "نسخ التشكيلة ما اتأكدش. راجع اللعبة والخانة، وبعدها أعد تشغيل البوت.",
        "rc_deck_mismatch": "الـAPI لسه مش شايف التشكيلة أو الأشكال المطلوبة. اللعب متوقف لحد التحقق.",
        "rc_unsupported_mode": "التحقق من التشكيلة المختارة متاح في 1v1 العادي.",
        "rc_changed": "اختيار التشكيلة اتغيّر أثناء التحقق.",
        "app_sub": "مزرعة كلاش الذكية", "soon": "قريبًا", "search_ph": "ابحث في كل الإعدادات… (Ctrl+K)",
        "search_none": "مفيش نتائج", "unsaved": "فيه تغييرات ما اتحفظتش", "all_saved": "كل التغييرات محفوظة",
        "autosave": "حفظ تلقائي", "start_all": "تشغيل الكل", "stop_all": "إيقاف الكل",
        "uptime": "مدة التشغيل", "ver": "الإصدار", "open_full_log": "فتح السجل الكامل",
        "quick_actions": "أوامر سريعة", "hero_summary": "ملخص الجلسة", "loot_gained": "اللوت المكسوب",
        "per_hour_chart": "اللوت في الساعة", "efficiency": "الكفاءة", "eff_sub": "نسبة الهجمات اللي جابت لوت",
        "live_state": "حالة البوت المباشرة", "minutes_short": "د", "seconds_short": "ث",
        "gauge_cpu": "المعالج", "gauge_ram": "الذاكرة", "splash_loading": "جاري التحميل…",
        "conn_lost": "مش قادر يوصل للبوت — بيحاول تاني", "conn_ok": "متصل",
        "filter_ph": "فلتر…", "level": "المستوى", "add_level": "إضافة مستوى", "drag_hint": "اسحب أي عنصر لمستوى تاني أو رتّبه",
        "add_item_ph": "اكتب اسم واضغط Enter", "remove_level": "حذف المستوى",
        "zoom_in": "تكبير", "zoom_out": "تصغير", "zoom_fit": "ملائمة", "coords": "الإحداثيات",
        "save_selection": "حفظ التحديد", "capture_shot": "التقاط صورة", "no_shot": "مفيش صورة لسه — دوس \"التقاط صورة\" والبوت شغال",
        "learned": "متعلّم", "not_learned": "مش متعلّم", "forget": "انسى", "draw_hint": "ارسم مربع على العنصر في الصورة، وبعدين دوس \"حفظ التحديد\"",
        "all_levels": "كل المستويات", "lv_info": "معلومات", "lv_warn": "تحذير", "lv_err": "خطأ", "raw": "النص الأصلي",
        "copy": "نسخ", "clear_view": "مسح العرض", "copied": "اتنسخ", "errors_n": "أخطاء", "warnings_n": "تحذيرات",
        "check_now": "افحص دلوقتي", "checking": "بيفحص…", "test_ping": "تجربة", "verify": "تحقق",
        "frameless_min": "تصغير", "frameless_max": "تكبير", "frameless_close": "إغلاق",
        "acc_settings": "الإعدادات", "acc_delete": "حذف", "acc_runtime": "شغال من",
        "time_from": "من", "time_to": "إلى", "days": "الأيام",
        "army_search_ph": "ابحث عن وحش أو تعويذة…", "selected": "متختار",
        "ready_title": "تجهيز البوت", "close": "إغلاق",
        "kpi_attacks": "هجمات", "kpi_searches": "عمليات بحث", "kpi_skipped": "قرى اتخطت", "kpi_upgrades": "ترقيات",
        "kpi_walls": "جدران", "kpi_cycles": "دورات", "kpi_avg": "متوسط الدورة",
        "total": "الإجمالي", "per_attack": "لكل هجمة", "per_hour": "في الساعة", "highest": "أعلى", "lowest": "أقل",
        "refresh_now": "تحديث", "reset": "تصفير", "time": "الوقت", "base": "القرية", "type": "النوع", "name": "الاسم",
        "home_v": "رئيسية", "builder_v": "ليلية", "rec_delete_q": "تمسح التسجيل ده؟",
        "plan_n": "التشكيلة", "use_it": "استخدمها", "active": "شغالة", "send_report": "رفع الأخطاء على GitHub",
        "save_report": "حفظ تقرير للمطور", "open_shots": "فتح فولدر الصور", "no_errors": "مفيش أخطاء",
        "update_check": "التحقق من التحديثات", "update_now": "تحديث الآن", "latest": "آخر إصدار", "current": "الإصدار الحالي",
        "tess_found": "Tesseract موجود", "tess_missing": "Tesseract مش موجود", "install": "تثبيت",
        "easyocr_fallback": "EasyOCR شغال كبديل لو Tesseract مش موجود", "privacy": "قبل الرفع البوت بيشيل الأسماء والمسارات من الرسائل",
        "account_n": "حساب", "no_recordings": "مفيش تسجيلات لسه",
        "sync_title": "نفس اللعب على كل الحسابات", "sync_sub": "خلّي كل الحسابات تلعب وتطوّر بنفس الطريقة بالظبط",
        "sync_on": "نفس الإعدادات لكل الحسابات", "sync_on_sub": "أي تغيير تعمله في حساب بيتطبق على كل الحسابات على طول",
        "copy_to_all_lbl": "انسخ إعدادات الحساب المفتوح دلوقتي لكل الحسابات التانية", "copy_to_all": "انسخ لكل الحسابات",
        "sync_note": "كل حساب بيختار جيشه وتسجيله لوحده: افتح الحساب من فوق، وسجّل له معركة بجيشه، واختار التشكيلة أو التسجيل بتاعه — ده مش بيتنسخ على الحسابات التانية. كل حاجة غير كده (الترقيات، الأسوار، الجدول…) بتبقى واحدة. وكل حساب لازم يبقى له نسخة محاكي لوحده (LDMultiPlayer ← نسخة جديدة) مربوطة بيه من شاشة تجهيز البوت.",
        "copy_from": "إعداداته زي", "copy_none": "إعدادات جديدة", "copied_from": "اتضاف الحساب بنفس إعدادات {a}",
        "copy_no_other": "مفيش حسابات تانية — ضيف حساب الأول", "copy_confirm": "هتتنسخ إعدادات {a} على {n} حساب تاني. موافق؟",
        "copy_done": "اتنسخت الإعدادات على {n} حساب",
        "never_close": "البوت ما يقفلش اللعبة أبدًا",
        "never_close_sub": "اللعبة والمحاكي بيفضلوا مفتوحين دايمًا — حتى في الاستراحات ولما المخازن تتملي ولما تقفل البوت. بتتقفل بس لما إنت تقفلها",
        "farm_max_walls": "تمكيس الأسوار",
        "farm_max_walls_sub": "يفضل يهاجم ويطوّر الأسوار كل ما المخازن تتملي لحد ما كل الأسوار توصل للماكس — وبيطوّر كل المباني الناقصة كمان، بس بيسيب بنّاء واحد فاضي دايمًا للأسوار",
        "walls_maxed_banner": "كل الأسوار وصلت للماكس",
        "upd_sub": "تحديث البرنامج لآخر إصدار", "discard": "تراجع عن التغييرات", "up": "لفوق", "down": "لتحت", "add": "إضافة",
        "emu_ld": "LDPlayer", "emu_bs": "BlueStacks", "emu_mumu": "MuMu Player", "lang_ar": "العربية", "lang_en": "English",
        "recent_attacks": "آخر الهجمات", "session_results_sub": "نتايج الجلسة الحالية من أول ما البوت اشتغل",
        "strategies": "اللي البوت اتعلمه", "strategies_sub": "متوسط اللوت لكل طريقة إنزال",
        "tg_need_token": "اكتب توكن بوت تيليجرام الأول", "ui_kind": "شكل البرنامج", "ui_kind_sub": "الواجهة الجديدة أو القديمة (بيتطبق لما تفتح البرنامج تاني)",
        "ui_qt": "الواجهة الجديدة (v4)", "ui_web": "الواجهة القديمة", "up_building": "مبنى", "up_wall": "سور", "up_lab": "مختبر",
        "up_pet": "حيوان", "session_since": "الجلسة من", "no_attacks": "مفيش هجمات لسه",
        "ra_live_vision": "رؤية YOLO المباشرة", "ra_live_detections": "وحدات مرصودة",
        "rl_vision": "مصدر الرؤية", "rl_source_large": "YOLO متزامن",
        "ra_snapshot": "لقطة من البوت · البث متوقف",
        "rl_source_combined": "YOLO والكاشف الاحتياطي على نفس الفريم",
        "rl_source_fast": "YOLO سريع متزامن", "rl_source_fallback": "الكاشف الاحتياطي الحالي",
        "rl_source_unknown": "غير معروف", "rl_units": "وحدة", "rl_tracks": "مسار",
        "rl_vision_ms": "زمن الرؤية",
        "rl_decision_age": "من التقاط الصورة للقرار",
        "rl_rollout": "محاكاة ٨ ثوانٍ مقابل الانتظار",
        "rl_saved_hp": "صحة أبراجنا المحفوظة",
        "rl_extra_damage": "ضرر إضافي لأبراج الخصم",
        "rl_spent_elixir": "إكسير مصروف",
        "rl_ally_value": "فرق قيمة الوحدات الباقية",
        "ra_live_no_units": "الموديل جاهز لكن مفيش وحدات مرصودة حالياً.",
        "ra_live_loading": "جاري تجهيز موديل الكشف…", "ra_live_error": "حصل خطأ في الكشف المحلي",
        "ra_live_waiting": "في انتظار صورة من بث اللعبة…",
        "ra_live_bot_note": "قرارات الكروت ومكان اللعب تظهر لما يكون بوت المعركة شغال.",
        "ra_picture_sub": "المربعات: أحمر = الخصم، أزرق = بتاعنا، أصفر = كشف YOLO مباشر ولسه الجهة مش مؤكدة · الشريط = الحياة · النقط: الحركات اللي المحرك جربها · الدواير البيضا: اختيارات الموديل · السهم الدهبي: من الكارت للمكان اللي اتلعب فيه",
    },
    "en": {
        "rm_readonly": "Analyze with the selected model from Model Manager.",
        "rm_mumu_live": "MuMu · Live",
        "ml_title": "Playing now",
        "ml_device": "Emulator",
        "ml_connected": "connected, frames arriving",
        "ml_quiet": "no frames from the model right now",
        "ml_mode_play": "Playing for real",
        "ml_mode_dry": "Dry run (no taps)",
        "ml_mode_watch": "Watching only",
        "ml_battle_yes": "In battle",
        "ml_battle_no": "Not in battle · waiting",
        "ml_battle_unknown": "Looking for the battle",
        "ml_timer": "Time",
        "ml_confidence": "Battle frames read",
        "ml_latency": "Decision time",
        "ml_frames": "frames",
        "ml_waiting": "Waiting",
        "ml_proposed": "Proposed",
        "ml_rejected": "rejected",
        "ml_simulated": "dry",
        "ml_played": "played",
        "ml_top_rejections": "Top rejection reasons",
        "ml_kind_proposed": "PROPOSED",
        "ml_kind_rejected": "REJECTED",
        "ml_kind_simulated": "DRY",
        "ml_kind_played": "PLAYED",
        "rm_visible_hand": "Matching observed hand {count}/4 · full deck unverified",
        "rm_hand_outside": "Observed cards outside deck",
        "rm_live_unavailable": "Live analysis is not available for the selected model or device. Check Vision source.",
        "su_mumu_advanced": "Advanced MuMu settings",
        "rm_mumu_link": "Link this Royale account to a MuMu instance in Setup.",
        "su_err_no_royale": "Official Clash Royale is not installed on this MuMu instance.",
        "su_err_failed_game": "The emulator could not open Clash Royale.",
        "su_failed_game": "Clash Royale did not open.",
        "rm_state_ready": "Ready",
        "rm_state_experimental": "Experimental",
        "rm_crbot_plays": "Let CR-Bot play the match",
        "rm_crbot_plays_tip": "Plays on the Live device (MuMu or phone) · checks elixir, card, target and frame age before every play · untick any time to stop playing at once · takes effect on Start",
        "rm_crbot_no_input": "CR-Bot cannot play",
        "rm_crbot_dry": "Dry run (no taps)",
        "rm_autoplay": "Start playing",
        "rm_play_stop": "Stop",
        "rm_advanced": "Advanced settings",
        "ep_title": "Choose the emulator to play on",
        "ep_sub": "Every emulator copy on this PC. Pick the one with Clash Royale; the model plays on that copy only (picture, AI and taps).",
        "ep_searching": "Looking for emulators…",
        "ep_found": "{n} copies found",
        "ep_none": "No emulator found. Install and start LDPlayer, MuMu or BlueStacks, then search again.",
        "ep_refresh": "Search again", "ep_cancel": "Cancel", "ep_start": "Start on this one",
        "ep_running": "running", "ep_stopped": "stopped (will be started)", "ep_no_adb": "ADB not connected",
        "ep_game_open": "game open", "ep_game_installed": "game installed", "ep_no_game": "Clash Royale not installed",
        "ep_linked": "linked to your account",
        "rm_autoplay_tip": "Stand on the lobby (Battle tab) and press: menu -> Training Camp -> the model plays the battle -> OK -> again · no trophies, no gems · Stop or F9 (even with the game in front) ends everything",
        "rm_autoplay_battles": "battles",
        "rm_autoplay_training": "Training Camp",
        "rm_emu_link": "Link this account to its {emulator} copy in Setup",
        "rm_emu_live": "{emulator} · Live",
        "ra_preview": "Screen preview",
        "ra_preview_tip": "Shows the emulator picture only - no AI, no input. The AI starts when you press Start.",
        "ra_idle": "Idle - nothing is running. Pick a model and press Start; Live and the AI start then.",
        "rm_autoplay_ladder": "Battle (players)",
        "rm_autoplay_mode_tip": "Training Camp: the game's trainer, no trophies · Battle: real players, trophies count",
        "rm_autoplay_wrong_deck": "The deck in the game is not the model's deck",
        "rm_autoplay_starting": "Starting the model and the device…",
        "rm_autoplay_restart": "Stop the running analysis, then press Auto play again",
        "rm_autoplay_no_device": "No Live device that can tap: choose CR-Bot and Live on MuMu or the phone",
        "rm_crbot_dry_tip": "Computes every play and draws the card slot and target on the Live picture without touching the screen · 20:9 screens stay dry until the layout is confirmed on your screenshots",
        "rm_state_incompatible": "Incompatible",
        "rm_state_needs_files": "Needs files",
        "rm_recorded_deck": "Deck from reviewed record",
        "rm_account_deck": "Current account deck",
        "rm_training_backend": "Board ONNX training · ClashRoyaleEnv C++ simulator",
        "rm_training_unsupported": "The simulator could not load all eight cards from this deck.",
        "rm_title": "Model Manager", "rm_model": "Model", "rm_checkpoint": "Checkpoint",
        "rm_deck": "Deck", "rm_device": "Device", "rm_input": "Vision source",
        "rm_everlight_review": "Reviewed 20-tick record with pending actions required · read only",
        "rm_reviewed": "Reviewed V4 record required · deck comes from the record · read only",
        "rm_review_file": "Select reviewed FirstLight record", "rm_last_proposal": "Last proposal",
        "rm_clip": "Recording", "rm_recording_only": "Recording only · Live unavailable", "rm_usb": "USB phone · read only",
        "ra_auto": "Auto", "rm_evolution": "Evolution", "rm_hero": "Hero",
        "rm_evolution_hero": "Evolution + Hero", "rm_average_elixir": "{value:.1f} average elixir",
        "rm_deck_sim": "Simulator deck · live gameplay unverified",
        "rm_deck_review": "Reviewed record deck · analysis only",
        "rm_deck_profile": "Matches the model profile · live gameplay unverified",
        "rm_engine_idle": "No model-manager analysis running",
        "rm_engine_pending": "{name} · waiting for inference",
        "rm_engine_active": "Active analysis engine · {name} · {device}",
        "ra_device_source": "Clash Royale device", "ra_phone_refresh": "Refresh device",
        "ra_device_usb": "Android Phone (USB)", "ra_device_wifi": "Android Phone (Wi-Fi)",
        "ra_phone_status": "Phone status", "ra_phone_authorized": "Connected and ADB authorized",
        "ra_phone_unauthorized": "Unlock the phone and approve the USB debugging prompt.",
        "ra_phone_portrait": "Portrait", "ra_phone_landscape": "Landscape",
        "ra_phone_quality": "Phone video quality", "ra_phone_reduced": "Reduced resolution", "ra_phone_native": "Native resolution",
        "ra_phone_fps": "Phone video frame rate", "ra_phone_overlays": "Phone detection overlays",
        "ra_live_source": "Live source", "ra_usb_device": "Android phone",
        "ra_usb_device_sub": "Devices authorized through ADB", "ra_usb_auto": "Auto-select one device",
        "ra_wifi": "Wi-Fi phone · read only", "ra_wifi_pair": "Pair Wi-Fi",
        "ra_wifi_pair_sub": "Enter the pairing address, port and temporary code shown in Wireless debugging.",
        "ra_wifi_paired": "Paired. Select the phone when it appears in the device list.",
        "rm_pick_clip": "Select recording", "rm_pick_evidence": "Select reviewed labels",
        "rm_start": "Start analysis", "rm_stop": "Stop analysis",
        "rm_starting": "Loading model…", "rm_stopping": "Stopping analysis…", "rm_stopped": "Analysis stopped", "rm_estop_done": "Emergency stop (F9): no more taps; analysis and battles stopped",
        "rm_failed": "Engine failed to start", "rm_missing": "Local checkpoint missing",
        "rm_checkpoint_only": "Checkpoint found · Clash Farmer runtime needs validation",
        "rm_sim": "C++ simulator", "rm_sim_only": "Board ONNX preview against the original checkpoint in the simulator",
        "rm_base_forms": "Base cards only · Evolution and Hero unsupported · read-only analysis",
        "rc_title": "Deck catalogue", "rc_search": "Search by deck or card",
        "rc_state": "Deck status", "rc_prev": "Previous", "rc_next": "Next",
        "rc_loading": "Loading…", "rc_empty": "No matching decks",
        "rc_unavailable": "The deck catalogue is unavailable", "rc_choose": "Select a deck from the list",
        "rc_games": "games", "rc_slot": "Deck slot", "rc_slot_current": "Active slot",
        "rc_select": "Save and open in game", "rc_clear": "Clear selection",
        "rc_none": "No deck selected from the catalogue.",
        "rc_pending": "Selection saved. The bot will check it when it starts.",
        "rc_checking": "Checking the selected deck.",
        "rc_ready": "The API confirmed the selected deck.",
        "rc_stop_first": "Stop the bot before changing the saved selection.",
        "rc_invalid_slot": "Choose a slot between 0 and 10.",
        "rc_unknown_deck": "The selected deck is unavailable.",
        "rc_unsupported_cards": "The bot cannot recognize a card in this deck. It will wait in the lobby if you select it.",
        "rc_arena_vision_unverified": "Arena detection for a card in this deck is unverified. The bot will wait before matchmaking.",
        "rc_unknown_card_ids": "Some cards do not have a verified game ID.",
        "rc_forms_known": "The bot will verify the cards and the required Evolution and Hero forms before a match.",
        "rc_forms_unknown": "The archive records the eight cards. Evolution and Hero forms are unknown.",
        "rc_forms_unavailable": "A required Evolution or Hero form is locked on this account.",
        "rc_cards_not_owned": "This account is missing one or more cards.",
        "rc_verification_api": "Connect your player tag and Clash Royale API key to verify the deck.",
        "rc_copy_failed": "Could not confirm the copy. Check the game and slot, then restart the bot.",
        "rc_deck_mismatch": "The API did not confirm the selected cards or forms. Matchmaking is paused.",
        "rc_unsupported_mode": "Catalogue verification is available in standard 1v1.",
        "rc_changed": "The selected deck changed during verification.",
        "app_sub": "Smart Clash farming", "soon": "Soon", "search_ph": "Search every setting… (Ctrl+K)",
        "search_none": "No results", "unsaved": "Unsaved changes", "all_saved": "All changes saved",
        "autosave": "Auto-save", "start_all": "Start all", "stop_all": "Stop all",
        "uptime": "Uptime", "ver": "Version", "open_full_log": "Open full log",
        "quick_actions": "Quick actions", "hero_summary": "Session summary", "loot_gained": "Loot gained",
        "per_hour_chart": "Loot per hour", "efficiency": "Efficiency", "eff_sub": "Share of attacks that brought loot",
        "live_state": "Live bot state", "minutes_short": "m", "seconds_short": "s",
        "gauge_cpu": "CPU", "gauge_ram": "RAM", "splash_loading": "Loading…",
        "conn_lost": "Can't reach the bot — retrying", "conn_ok": "Connected",
        "filter_ph": "Filter…", "level": "Level", "add_level": "Add level", "drag_hint": "Drag items between levels to reorder",
        "add_item_ph": "Type a name and press Enter", "remove_level": "Remove level",
        "zoom_in": "Zoom in", "zoom_out": "Zoom out", "zoom_fit": "Fit", "coords": "Coordinates",
        "save_selection": "Save selection", "capture_shot": "Capture screenshot", "no_shot": "No screenshot yet — press \"Capture\" while the bot runs",
        "learned": "Learned", "not_learned": "Not learned", "forget": "Forget", "draw_hint": "Draw a box over the element, then press \"Save selection\"",
        "all_levels": "All levels", "lv_info": "Info", "lv_warn": "Warning", "lv_err": "Error", "raw": "Raw text",
        "copy": "Copy", "clear_view": "Clear view", "copied": "Copied", "errors_n": "Errors", "warnings_n": "Warnings",
        "check_now": "Check now", "checking": "Checking…", "test_ping": "Test", "verify": "Verify",
        "frameless_min": "Minimize", "frameless_max": "Maximize", "frameless_close": "Close",
        "acc_settings": "Settings", "acc_delete": "Delete", "acc_runtime": "Running for",
        "time_from": "From", "time_to": "To", "days": "Days",
        "army_search_ph": "Search a troop or spell…", "selected": "Selected",
        "ready_title": "Bot setup", "close": "Close",
        "kpi_attacks": "Attacks", "kpi_searches": "Searches", "kpi_skipped": "Skipped", "kpi_upgrades": "Upgrades",
        "kpi_walls": "Walls", "kpi_cycles": "Cycles", "kpi_avg": "Avg cycle",
        "total": "Total", "per_attack": "Per attack", "per_hour": "Per hour", "highest": "Highest", "lowest": "Lowest",
        "refresh_now": "Refresh", "reset": "Reset", "time": "Time", "base": "Village", "type": "Type", "name": "Name",
        "home_v": "Home", "builder_v": "Builder", "rec_delete_q": "Delete this recording?",
        "plan_n": "Loadout", "use_it": "Use", "active": "Active", "send_report": "Upload errors to GitHub",
        "save_report": "Save report for the developer", "open_shots": "Open screenshots folder", "no_errors": "No errors",
        "update_check": "Check for updates", "update_now": "Update now", "latest": "Latest", "current": "Current",
        "tess_found": "Tesseract found", "tess_missing": "Tesseract missing", "install": "Install",
        "easyocr_fallback": "EasyOCR is used when Tesseract is missing", "privacy": "Names and paths are removed before upload",
        "account_n": "Account", "no_recordings": "No recordings yet",
        "sync_title": "Same play on every account", "sync_sub": "Make every account play and upgrade exactly the same way",
        "sync_on": "Same settings for all accounts", "sync_on_sub": "Any change on one account applies to every account",
        "copy_to_all_lbl": "Copy the open account's settings to all other accounts", "copy_to_all": "Copy to all",
        "sync_note": "Each account picks its own army and recording (open the account at the top, record a battle with its army, choose its loadout) - that is never copied. Everything else (upgrades, walls, schedule…) stays the same. Each account needs its own emulator copy, linked on the setup screen.",
        "copy_from": "Settings like", "copy_none": "New settings", "copied_from": "Account added with the settings of {a}",
        "copy_no_other": "No other accounts — add one first", "copy_confirm": "Copy the settings of {a} to {n} other account(s)?",
        "copy_done": "Settings copied to {n} account(s)",
        "never_close": "Never close the game",
        "never_close_sub": "The game and the emulator always stay open - during breaks, when storages are full and when the bot stops. Only you close them",
        "farm_max_walls": "Max all walls",
        "farm_max_walls_sub": "Keep farming and upgrade walls every time the storages are full until every wall is maxed; buildings are upgraded too, always keeping one builder free for walls",
        "walls_maxed_banner": "Every wall is maxed",
        "upd_sub": "Get the latest version", "discard": "Discard changes", "up": "Up", "down": "Down", "add": "Add",
        "emu_ld": "LDPlayer", "emu_bs": "BlueStacks", "emu_mumu": "MuMu Player", "lang_ar": "العربية", "lang_en": "English",
        "recent_attacks": "Recent attacks", "session_results_sub": "Results of the current session",
        "strategies": "What the bot learned", "strategies_sub": "Average loot per deployment strategy",
        "tg_need_token": "Enter the Telegram bot token first", "ui_kind": "Interface", "ui_kind_sub": "New or classic window (applies on next start)",
        "ui_qt": "New interface (v4)", "ui_web": "Classic interface", "up_building": "Building", "up_wall": "Wall", "up_lab": "Lab",
        "up_pet": "Pet", "session_since": "Session since", "no_attacks": "No attacks yet",
        "ra_live_vision": "Live YOLO vision", "ra_live_detections": "units detected",
        "rl_vision": "Vision source", "rl_source_large": "YOLO, current frame",
        "rl_source_combined": "YOLO and fallback, current frame",
        "ra_snapshot": "Bot snapshot · live video paused",
        "rl_source_fast": "Fast YOLO, current frame", "rl_source_fallback": "Current-frame fallback",
        "rl_source_unknown": "Unknown", "rl_units": "units", "rl_tracks": "tracks",
        "rl_vision_ms": "vision time",
        "rl_decision_age": "capture to decision",
        "rl_rollout": "8-second simulation vs waiting",
        "rl_saved_hp": "our tower HP saved",
        "rl_extra_damage": "extra opponent tower damage",
        "rl_spent_elixir": "elixir spent",
        "rl_ally_value": "change in surviving troop value",
        "ra_live_no_units": "The model is ready but has no unit detections right now.",
        "ra_live_loading": "Loading the detection model…", "ra_live_error": "Local detection failed",
        "ra_live_waiting": "Waiting for a game video frame…",
        "ra_live_bot_note": "Card choices and placements appear while the battle bot loop is running.",
        "ra_picture_sub": "Boxes: red = theirs, blue = ours, yellow = live YOLO with ownership not yet known · bar = life · dots: engine candidate moves · white rings: model choices · gold arrow: the played card and placement",
    },
}

EXTRA["ar"]["ra_emulator_preview"] = "معاينة المحاكي"
EXTRA["en"]["ra_emulator_preview"] = "Emulator preview"

EXTRA["ar"].update(rc_opened_copy="رابط النسخ اتفتح في اللعبة. اختار الخانة المطلوبة وأكّد النسخ.",
                   rc_failed_open="الاختيار محفوظ. فتح رابط النسخ تعذّر. افتح المحاكي المرتبط بالحساب وحاول تاني.")
EXTRA["en"].update(rc_opened_copy="Copy link opened in Clash Royale. Choose the intended slot and confirm the copy.",
                   rc_failed_open="Selection saved. Could not open the copy link. Open the linked emulator and retry.")

LANG = "ar"
_listeners = []
_LOG_RULES = [(re.compile(src), rep) for src, rep in _DATA["log"]]


def set_lang(lang):
    global LANG
    LANG = "en" if lang == "en" else "ar"
    for fn in list(_listeners):
        try: fn()
        except RuntimeError: _listeners.remove(fn) # widget already deleted


def on_lang(fn):
    """Call fn whenever the language changes (widgets re-apply their texts)."""
    _listeners.append(fn)
    return fn


def is_rtl():
    return LANG == "ar"


def tr(key):
    for table in (EXTRA.get(LANG, {}), _DATA.get(LANG, {}), EXTRA["en"], _DATA["en"]):
        if key in table: return table[key]
    return key


def unit_name(name):
    if LANG == "ar" and name in _DATA["unit_ar"]: return _DATA["unit_ar"][name]
    return name.replace("_", " ")


_WHY = [("the video library (av) is not installed", "مكتبة الفيديو (av) مش متسطّبة — حدّث البرنامج"),
        ("the emulator did not start the stream", "المحاكي ما شغّلش البث"),
        ("the emulator sent no picture", "المحاكي ما بعتش صورة"),
        ("the stream shows something else than the game", "البث بيوري حاجة غير اللعبة"),
        ("the stream server file is missing", "ملف سيرفر البث ناقص — البوت بينزّله لوحده"),
        ("LDPlayer window not found", "مش لاقي نافذة LDPlayer"),
        ("LDPlayer window is minimized", "نافذة LDPlayer متصغّرة — مش مشكلة، الشاشة اللايف بتشتغل وهي متصغّرة"),
        ("pw3", "النافذة"), ("pw2", "النافذة كاملة"), ("screen", "الشاشة"),
        (": nothing", ": مفيش صورة"), (": black", ": صورة سودة"), ("different", "مختلفة عن اللعبة")]


def why_ar(text):
    """A capture problem (English, from the bot) in plain Egyptian Arabic."""
    if LANG != "ar" or not text: return text
    for en, ar in _WHY: text = text.replace(en, ar)
    return text


def translate_log(msg):
    """Arabic text for a log message (English original when no rule matches or English is chosen)."""
    if LANG != "ar": return msg
    for rx, rep in _LOG_RULES:
        m = rx.search(msg)
        if not m: continue
        if rep == "fn:storage":
            kind, value = m.group(1), m.group(2)
            return f"عرف حجم مخزن {'الدهب' if kind == 'gold' else 'الإكسير'}: {int(value):,}"
        if rep == "fn:round":
            jobs = {"attack & farm": "هجوم وفارم", "buildings": "ترقية المباني", "walls": "الأسوار", "lab": "المعمل",
                    "heroes & pets": "الأبطال والحيوانات", "builder base": "القرية الليلية"}
            parts = [jobs.get(j.strip(), j.strip()) for j in m.group(2).split(",")]
            return f"▶ الجولة {m.group(1)}: هيعمل " + " ← ".join(parts)
        if rep == "fn:capture_live":
            return f"الشاشة اللايف مش متاحة ({why_ar(m.group(1))}) — بيجرّب التصوير من النافذة"
        if rep == "fn:capture_window":
            return f"التصوير من نافذة LDPlayer مش متاح ({why_ar(m.group(1))}) — شغال بالطريقة العادية"
        if rep == "fn:troopbar":
            names = [n.strip() for n in m.group(1).split(",")]
            return "شريط الجيش: " + "، ".join("؟" if n == "?" else "بطل" if n == "hero" else unit_name(n) for n in names)
        if rep in ("fn:spellcard", "fn:spellcast"):
            ar = {"lightning": "البرق", "earthquake": "الزلزال", "freeze": "التجميد", "invisibility": "الإخفاء",
                  "poison": "السم", "rage": "الغضب", "haste": "السرعة", "healing": "العلاج", "recall": "الاستدعاء",
                  "totem": "التوتم", "overgrowth": "النمو", "jump": "القفز", "clone": "الاستنساخ", "skeleton": "الهياكل",
                  "bat": "الخفافيش", "revive": "الإحياء", "ice_block": "الجليد", "fury": "الهياج"}
            where = {"air_defense": "على دفاعات الجو اللي قريبة", "cluster": "على الدفاعات المتجمعة في الطريق",
                     "strong": "على أقوى دفاع قدام الجيش", "clan": "على كلان كاسل العدو", "front": "قدام الجيش"}
            if rep == "fn:spellcard": return f"🪄 عرف كارت السبيل: {ar.get(m.group(1), m.group(1))}"
            return f"🪄 رمى {ar.get(m.group(1), m.group(1))} ×{m.group(2)} {where.get(m.group(3), '')}"
        if rep == "fn:netcheck":
            t = m.group(1)
            v = {"pc_offline": "النت مقطوع على الجهاز", "emulator_offline": "LDPlayer مش واصل للنت",
                 "game_server": "سيرفر اللعبة مش بيرد", "ok": "النت شغال — المشكلة من اللعبة نفسها"}
            verdict = next((ar for k, ar in v.items() if f"({k})" in t), "")
            return ("📡 فحص النت: الجهاز " + ("✓" if "PC ok" in t else "✗") + "، LDPlayer " +
                    ("✓" if "LDPlayer ok" in t else ("✗" if "LDPlayer OFFLINE" in t else "؟")) + "، سيرفر اللعبة " +
                    ("✓" if "server ok" in t else "✗") + (f" — {verdict}" if verdict else ""))
        if rep == "fn:missed":
            kinds = m.group(2).strip(" ()")
            for en, ar in (("troop", "وحش"), ("hero", "بطل"), ("clan", "كلان كاسل"), ("None", "مش معروف")): kinds = kinds.replace(en, ar)
            return f"⚠️ {m.group(1)} كارت ما نزلش في أي مكان" + (f" ({kinds})" if kinds else "")
        if rep == "fn:btiming":
            t = m.group(1)
            for en, ar in (("waiting for the base", "انتظار القرية"), ("clouds", "السحاب"), ("zoom", "الزووم"),
                           ("eyes", "العيون"), ("red line", "الخط الأحمر"), ("recording ready", "تجهيز التسجيل"),
                           ("pictures:", "التصوير:"), ("stream", "لايف"), ("window", "النافذة"), ("adb", "ADB")):
                t = t.replace(en, ar)
            return "⏱️ وقت بداية الهجمة: " + t.replace("s,", " ث،").replace("s ", " ث ")
        if rep == "fn:smart":
            sides = {"bottom-left": "اللي تحت شمال", "bottom-right": "اللي تحت يمين", "top-left": "اللي فوق شمال",
                     "top-right": "اللي فوق يمين", "left": "الشمال", "right": "اليمين", "bottom": "اللي تحت"}
            return (f"🧠 هجوم ذكي: اختار الجهة {sides.get(m.group(1), m.group(1))} (أضعف جهة — خطورتها {m.group(2)}) "
                    f"— {m.group(3)} أماكن إنزال على العشب")
        if rep.startswith("res:"):            # the resource names in Arabic too
            try: out = rx.sub(rep[4:], msg, count=1)
            except (re.error, IndexError): return msg
            for en, ar in ((" elixir", " إكسير"), (" gold", " دهب"), (" dark", " دارك")): out = out.replace(en, ar)
            return out
        try: return rx.sub(rep, msg, count=1)
        except (re.error, IndexError): return msg
    return msg
