import React, { useState } from 'react'
import { Eye, EyeOff, Lock, LogIn, MessageSquare, RefreshCw, User, UserPlus } from 'lucide-react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { login, register } from '../api'
import { useI18n } from '../i18n'

interface LoginPageProps {
  showToast: (msg: string, type?: 'success' | 'error' | 'info') => void
}

export const LoginPage: React.FC<LoginPageProps> = ({ showToast }) => {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const { lang, setLang, t } = useI18n()
  const redirectParam = searchParams.get('redirect') || ''

  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    const u = username.trim()
    if (!u || !password) {
      setError(t('login.errMissing'))
      return
    }
    setSubmitting(true)
    try {
      const res = mode === 'login' ? await login(u, password) : await register(u, password)
      const { role } = res.user
      const roleLabel = role === 'ADMIN' ? t('role.ADMIN') : t('role.USER')
      showToast(
        mode === 'login'
          ? t('login.toastSignedIn', { username: res.user.username, role: roleLabel })
          : t('login.toastCreated', { role: roleLabel }),
        'success'
      )

      if (role === 'ADMIN') {
        const target = redirectParam.startsWith('/') ? redirectParam : '/admin'
        navigate(target, { replace: true })
      } else {
        if (redirectParam.startsWith('/admin')) {
          showToast(t('login.toastUserRedirect'), 'info')
        }
        navigate('/user', { replace: true })
      }
    } catch (err: any) {
      setError(err.message || (mode === 'login' ? t('login.errSignIn') : t('login.errRegister')))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="login-shell">
      <div className="login-card">
        <div className="login-top-row">
          <div className="login-brand-pill">
            <img className="brand-logo" src="/certabot-mark.png" alt="" width={30} height={30} />
            <span className="login-brand-name">{t('nav.brand')}</span>
          </div>
          <div className="lang-toggle-group" role="group" aria-label={t('nav.language')}>
            <button
              type="button"
              className={`lang-pill ${lang === 'en' ? 'active' : ''}`}
              onClick={() => setLang('en')}
            >
              EN
            </button>
            <button
              type="button"
              className={`lang-pill ${lang === 'vi' ? 'active' : ''}`}
              onClick={() => setLang('vi')}
            >
              VI
            </button>
          </div>
        </div>

        <div className="login-brand">
          <img className="login-logo" src="/certabot-logo.png" alt="Certabot" width={150} height={190} />
          <div>
            <h1>{mode === 'login' ? t('login.signIn') : t('login.createAccount')}</h1>
            <p>{mode === 'login' ? t('login.subLogin') : t('login.subRegister')}</p>
          </div>
        </div>

        <div className="login-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'login'}
            className={`login-tab ${mode === 'login' ? 'active' : ''}`}
            onClick={() => {
              setMode('login')
              setError(null)
            }}
          >
            <LogIn size={14} />
            <span>{t('login.signIn')}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'register'}
            className={`login-tab ${mode === 'register' ? 'active' : ''}`}
            onClick={() => {
              setMode('register')
              setError(null)
            }}
          >
            <UserPlus size={14} />
            <span>{t('login.register')}</span>
          </button>
        </div>

        <form onSubmit={handleSubmit} className="login-form">
          <div className="form-group">
            <label className="form-label" htmlFor="login-username">
              {t('login.username')}
            </label>
            <div className="input-with-icon">
              <User size={15} className="input-icon" />
              <input
                id="login-username"
                className="input"
                type="text"
                autoComplete="username"
                autoFocus
                placeholder={t('login.usernamePlaceholder')}
                value={username}
                onChange={(e) => setUsername(e.target.value)}
              />
            </div>
          </div>

          <div className="form-group">
            <label className="form-label" htmlFor="login-password">
              {t('login.password')}
            </label>
            <div className="input-with-icon">
              <Lock size={15} className="input-icon" />
              <input
                id="login-password"
                className="input"
                type={showPassword ? 'text' : 'password'}
                autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                placeholder="••••••••"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
              <button
                type="button"
                className="input-action"
                onClick={() => setShowPassword((v) => !v)}
                aria-label={showPassword ? t('login.hidePassword') : t('login.showPassword')}
              >
                {showPassword ? <EyeOff size={15} /> : <Eye size={15} />}
              </button>
            </div>
          </div>

          {error && (
            <div className="login-error" role="alert">
              {error}
            </div>
          )}

          <button type="submit" className="btn btn-primary login-submit" disabled={submitting}>
            {submitting ? (
              <>
                <RefreshCw size={15} className="spinner" />
                <span>{mode === 'login' ? t('login.signingIn') : t('login.creatingAccount')}</span>
              </>
            ) : (
              <span>{mode === 'login' ? t('login.signIn') : t('login.createUserBtn')}</span>
            )}
          </button>
        </form>

        <div className="login-footer">
          <Link to="/user" className="link-btn">
            <MessageSquare size={14} />
            <span>{t('login.backToChat')}</span>
          </Link>
        </div>
      </div>
    </div>
  )
}
