// Where the web app finds the backend. Picks local vs live automatically from the page's address.
// Leave apiBase empty to run without accounts (prototype mode).
const LOCAL = ['localhost', '127.0.0.1'].includes(location.hostname);

window.FS_CONFIG = LOCAL
  ? {
      apiBase: 'http://localhost:8001',
      googleClientId: '',          // optional locally; dev login is used instead
      devLogin: true,              // needs DEV_LOGIN=true in backend/.env
    }
  : {
      apiBase: 'https://becoming-api.onrender.com',
      googleClientId: '757802082133-45hnq800gq2vig1nhlgnh3fib4jvskjs.apps.googleusercontent.com', // same as GOOGLE_CLIENT_ID on Render
      devLogin: false,             // never true on the live site
    };
