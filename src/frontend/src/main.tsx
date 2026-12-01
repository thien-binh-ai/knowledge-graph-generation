import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router'
import App from './App'
import './index.css'

document.documentElement.dataset.theme =
  localStorage.getItem('kg_theme') ?? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')

ReactDOM.createRoot(document.getElementById('root') as HTMLElement).render(
  <React.StrictMode>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </React.StrictMode>
)
