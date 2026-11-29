/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        kiosk: {
          bg: '#090F1E',
          surface: '#111A2E',
          border: '#1F2D4A',
          accent: '#2563EB',
        },
      },
    },
  },
  plugins: [],
};
