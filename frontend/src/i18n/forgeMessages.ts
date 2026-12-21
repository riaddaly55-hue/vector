/** Engineering forge strings (Directive #4): CAD assembly viewer and materials. English and Arabic. */

export const forgeEn = {
  "forge.loading": "Loading the CAD result…",
  "forge.unavailable": "The CAD result could not be shown",
  "forge.canvas": "Interactive 3D view of the CAD assembly",
  "forge.joints": "Joints (within their limits)",
  "forge.verified": "verified",
  "forge.not_verified": "NOT verified",
  "forge.mass": "mass",
  "forge.parts": "parts",
  "forge.part": "Part",
  "forge.material": "Material",
  "forge.checks": "checks",
  "forge.failed": "failed checks",
  "forge.clear": "sampled poses clear (this joint only)",
  "forge.no_mesh": "Too detailed to draw here (download the STEP file)",
  "forge.download": "Download",
  "forge.show": "View assembly in 3D",
  "forge.hide": "Hide 3D view",
  "forge.note": "OpenCascade B-rep geometry, tessellated for display; parts placed with the engine's joint formula.",
} as const;

export type ForgeKey = keyof typeof forgeEn;

export const forgeAr: Record<ForgeKey, string> = {
  "forge.loading": "جارٍ تحميل نتيجة التصميم…",
  "forge.unavailable": "تعذّر عرض نتيجة التصميم",
  "forge.canvas": "عرض تفاعلي ثلاثي الأبعاد للتجميعة",
  "forge.joints": "المفاصل (ضمن حدودها)",
  "forge.verified": "تم التحقق",
  "forge.not_verified": "لم يتم التحقق",
  "forge.mass": "الكتلة",
  "forge.parts": "أجزاء",
  "forge.part": "الجزء",
  "forge.material": "المادة",
  "forge.checks": "فحوص",
  "forge.failed": "فحوص فاشلة",
  "forge.clear": "أوضاع عيّنة بلا تداخل (هذا المفصل وحده)",
  "forge.no_mesh": "أكثر تفصيلًا من أن يُرسم هنا (نزّل ملف STEP)",
  "forge.download": "تنزيل",
  "forge.show": "عرض التجميعة ثلاثيًا",
  "forge.hide": "إخفاء العرض الثلاثي",
  "forge.note": "هندسة B-rep من OpenCascade مُقسّمة للعرض؛ الأجزاء موضوعة بصيغة المفاصل نفسها في المحرك.",
};
