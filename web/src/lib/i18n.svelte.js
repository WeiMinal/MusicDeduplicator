import chinese from './zh-CN.json';

const preference = 'musicdedup-language';
function savedLanguage() {
  try { return localStorage.getItem(preference) === 'zh-CN' ? 'zh-CN' : 'en'; }
  catch { return 'en'; }
}

export const locale = $state({ language: savedLanguage() });

export function changeLanguage(language) {
  locale.language = language;
  try { localStorage.setItem(preference, language); } catch { /* Storage may be disabled. */ }
}

export function tr(message, ...values) {
  const template = locale.language === 'zh-CN' && Object.hasOwn(chinese, message)
    ? chinese[message] : message;
  if (!values.length) return template;
  return template.replace(/\{(\d+)\}/g, (_, index) => String(values[index]));
}
