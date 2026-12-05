import { createContext, useCallback, useContext } from 'react'
import { AccountError, LOCALES, type Locale } from './accounts'

export const LANGUAGE_KEY = 'gba:interface-language'
export const LanguageContext = createContext<Locale>('zh-CN')

export function storedLanguage(): Locale {
  const value = localStorage.getItem(LANGUAGE_KEY)
  return value && Object.hasOwn(LOCALES, value) ? value as Locale : 'zh-CN'
}

export function useUi() {
  const locale = useContext(LanguageContext)
  const tr = useCallback((simplified: string, traditional: string, english: string) => (
    locale === 'en' ? english : locale === 'zh-HK' ? traditional : simplified
  ), [locale])
  return { locale, tr }
}

type Translate = ReturnType<typeof useUi>['tr']

export function accountError(error: unknown, tr: Translate): string {
  const code = error instanceof AccountError ? error.code : ''
  switch (code) {
    case 'invalid_email': return tr('请输入有效的邮箱地址。', '請輸入有效的電郵地址。', 'Enter a valid email address.')
    case 'invalid_login': return tr('邮箱或密码不正确。', '電郵或密碼不正確。', 'The email or password is incorrect.')
    case 'invalid_code': return tr('验证码无效或已过期。', '驗證碼無效或已過期。', 'The verification code is invalid or expired.')
    case 'email_in_use': return tr('该邮箱已注册。', '此電郵已註冊。', 'This email is already registered.')
    case 'code_rate_limit': return tr('发送过于频繁，请稍后再试。', '發送過於頻繁，請稍後再試。', 'Too many requests. Try again later.')
    case 'smtp_not_configured': return tr('注册邮件服务尚未配置。', '註冊電郵服務尚未設定。', 'Registration email is not configured.')
    case 'smtp_send_failed': return tr('验证码发送失败，请稍后重试。', '驗證碼發送失敗，請稍後再試。', 'Could not send the code. Try again later.')
    case 'account_secret_missing': return tr('服务器尚未配置账号密钥。', '伺服器尚未設定帳戶密鑰。', 'The server account secret is not configured.')
    case 'admin_not_configured': return tr('服务器尚未配置管理员账号。', '伺服器尚未設定管理員帳戶。', 'The administrator account is not configured.')
    case 'admin_login_required':
    case 'login_required': return tr('登录已过期，请重新登录。', '登入已過期，請重新登入。', 'Your session expired. Sign in again.')
    case 'invalid_form': return tr('请检查填写的内容。', '請檢查填寫的內容。', 'Check the information you entered.')
    case 'invalid_avatar': return tr('请选择有效的 JPG、PNG 或 WebP 图片。', '請選擇有效的 JPG、PNG 或 WebP 圖片。', 'Choose a valid JPG, PNG or WebP image.')
    case 'avatar_too_large': return tr('头像图片不能超过 2 MB。', '頭像圖片不可超過 2 MB。', 'The avatar must be under 2 MB.')
    case 'invalid_api_key': return tr('请输入有效的 DeepSeek API Key。', '請輸入有效的 DeepSeek API Key。', 'Enter a valid DeepSeek API key.')
    default: return tr('操作未完成，请稍后重试。', '操作未完成，請稍後再試。', 'Something went wrong. Try again later.')
  }
}
