import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import './styles/tokens.css';
import './styles/app.css';
import './styles/theme.css';

const HomeDemo = React.lazy(() => import('./pages/HomeDemo'));
const page = /^\/demo\/home\/?$/.test(location.pathname)
  ? <React.Suspense fallback={null}><HomeDemo /></React.Suspense>
  : <App />;

createRoot(document.getElementById('root')!).render(<React.StrictMode>{page}</React.StrictMode>);
