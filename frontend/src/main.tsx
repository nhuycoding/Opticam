import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';
import { OptiCamCursor } from './components/motion/OptiCamCursor';
import './styles.css';
import './components/motion/optical-graphics.css';
import './components/motion/opticam-cursor.css';

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
    <OptiCamCursor />
  </React.StrictMode>,
);
