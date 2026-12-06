import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import './styles/tokens.css';
import './styles/app.css';
import './styles/theme.css';

import HomePage from './pages/HomePage';
const page = /^\/demo\/home\/?$/.test(location.pathname)
  ? <HomePage />
  : <App />;

createRoot(document.getElementById('root')!).render(<React.StrictMode>{page}</React.StrictMode>);
