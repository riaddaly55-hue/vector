import type { Lang } from "../i18n/messages";

/** Arabic for the words the designs themselves bring: sizes, steps, counts and motions.
 *  `backend/tests/test_studio_words.py` checks that no word of a design is missing here. */
export const AR: Record<string, string> = {
  // sizes
  "Radius at the hinge line": "نصف القطر عند خط المفصلات",
  "Dome height above the hinge line": "ارتفاع القبة فوق خط المفصلات",
  "Gap between panels": "الفجوة بين الألواح",
  "Panel thickness": "سماكة اللوح",
  "Opening angle of the petals": "زاوية فتح البتلات",
  "Opening angle of the crown panels": "زاوية فتح ألواح التاج",
  "Finish: 0 dark/orange, 1 silver/gold": "اللون: 0 داكن وبرتقالي، 1 فضي وذهبي",
  "Upper leg, hip axis to knee axis": "الساق العليا، من محور الورك إلى محور الركبة",
  "Lower leg, knee axis to foot": "الساق السفلى، من محور الركبة إلى القدم",
  "Body between the bulkheads": "طول الجسم بين الحاجزين",
  "Body width": "عرض الجسم",
  "Gap between cover plates": "الفجوة بين ألواح التغطية",
  "Coils of each leg spring": "عدد لفات نابض كل ساق",
  "Finish: 0 graphite/orange, 1 white/gold": "اللون: 0 رصاصي وبرتقالي، 1 أبيض وذهبي",
  "Upper arm length (J2 to J3)": "طول العضد (J2 إلى J3)",
  "Forearm length (J3 to J5)": "طول الساعد (J3 إلى J5)",
  "Base tower diameter": "قطر برج القاعدة",
  "Upper arm thickness": "سماكة العضد",
  "Housing edge fillet": "تدوير حواف الغلاف",
  "Base plate size": "مقاس لوح القاعدة",
  "Finish: 0 silver/graphite, 1 white/amber": "اللون: 0 فضي ورصاصي، 1 أبيض وعنبري",
  // steps
  Shell: "الغلاف", "Panel split": "تقسيم الألواح", "Petal hinges": "مفصلات البتلات", "Crown hinges": "مفصلات التاج", Linkages: "أذرع الوصل",
  "Frame plates": "ألواح الهيكل", "Covers, vents and fins": "الأغطية وفتحات التهوية والزعانف", "Hip carriers": "حوامل الورك", "Upper legs": "السيقان العليا",
  "Knee linkages": "أذرع وصل الركبة", "Spring struts": "الدعامات النابضة", "Lower legs and feet": "السيقان السفلى والأقدام",
  base_plate: "لوح القاعدة", base_tower: "برج القاعدة", turret: "البرج الدوار", upper_arm: "العضد", upper_arm_bores: "ثقوب محامل العضد",
  upper_arm_pockets: "فتحات تخفيف العضد", forearm: "الساعد", wrist_yoke: "شوكة المعصم", wrist_body: "جسم المعصم",
  // kinds of steps
  revolve: "دوران", cut: "قص", hinge: "مفصل", linkage: "وصل", plates: "ألواح", layers: "طبقات", spring: "نابض", box: "صندوق", cylinder: "أسطوانة",
  rounded_box: "صندوق مدوّر", link: "وصلة", hole: "ثقب", beam: "عارضة", yoke: "شوكة", block: "كتلة",
  // sizes of steps
  radius: "نصف القطر", height: "الارتفاع", gap: "الفجوة", thickness: "السماكة", panels: "الألواح", angle: "الزاوية", crank: "المرفق", rod: "الذراع",
  body_length: "طول الجسم", body_width: "عرض الجسم", plate_gap: "فجوة الألواح", upper_leg: "الساق العليا", lower_leg: "الساق السفلى", spring_coils: "اللفات",
  wire: "السلك", size: "المقاس", diameter: "القطر", wall: "الجدار", length: "الطول", width: "العرض", hub_r0: "نصف قطر الطرف 1", hub_r1: "نصف قطر الطرف 2",
  fillet: "التدوير", J2_bore: "ثقب J2", J3_bore: "ثقب J3", edge: "الحافة", count: "العدد", diameter_1: "القطر 1", diameter_2: "القطر 2",
  J3_to_J5: "J3 إلى J5", cheek_gap: "فجوة الشوكة", tube_r: "نصف قطر الأنبوب", depth: "العمق",
  // counts
  solids: "أجسام", parts: "قطع", fasteners: "براغٍ ومثبتات", motors: "محركات", joints: "مفاصل", triangles: "مثلثات",
  // units
  mm: "مم", deg: "درجة",
};

/** A word of a design in the language of the screen. */
export const say = (word: string, lang: Lang): string => (lang === "ar" && AR[word]) || word.replaceAll("_", " ");
