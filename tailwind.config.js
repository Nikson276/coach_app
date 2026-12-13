/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["templates/**/*.html", "static/js/**/*.js"],
  theme: {
    extend: {},
  },
  corePlugins: {
    // цветовые утилиты не используем — цвета только через CSS-переменные темы Telegram
    // (обычные плагины оставляем включёнными, просто не применяем цветовые классы)
  },
};
