import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

// 카테고리 순서/라벨 — 백엔드(apps/builds/services/owned_parts.py)의 _CATEGORY_MODELS와 동일한 키를 쓴다.
const CATEGORIES: { key: string; label: string }[] = [
  { key: 'cpu', label: 'CPU' },
  { key: 'motherboard', label: '메인보드' },
  { key: 'gpu', label: 'GPU' },
  { key: 'ram', label: 'RAM' },
  { key: 'storage', label: '저장장치' },
  { key: 'psu', label: 'PSU' },
  { key: 'cooler', label: '쿨러' },
  { key: 'case', label: '케이스' },
]

export default function OwnedPartsInput() {
  const navigate = useNavigate()

  // enabled=true(보유함, 입력 가능) / false(보유 안 함, 새로 구매 — 입력칸 비활성화)
  const [enabled, setEnabled] = useState<Record<string, boolean>>(
    Object.fromEntries(CATEGORIES.map((c) => [c.key, true]))
  )
  const [values, setValues] = useState<Record<string, string>>(
    Object.fromEntries(CATEGORIES.map((c) => [c.key, '']))
  )
  const [budget, setBudget] = useState('')
  const [error, setError] = useState<string | null>(null)

  const handleValueChange = (key: string, value: string) => {
    setValues((prev) => ({ ...prev, [key]: value }))
  }

  const handleToggle = (key: string, on: boolean) => {
    setEnabled((prev) => ({ ...prev, [key]: on }))
    // 꺼지면(새로 구매) 입력해둔 텍스트는 의미가 없으니 비워둔다.
    if (!on) {
      setValues((prev) => ({ ...prev, [key]: '' }))
    }
  }

  const handleSubmit = () => {
    setError(null)
    if (!budget || Number(budget) <= 0) {
      setError('예산을 입력해주세요.')
      return
    }
    // 보유(enabled=true)로 켜뒀는데 이름을 안 쓴 칸이 있으면 확인이 필요하다는 걸 미리 알려준다.
    const missing = CATEGORIES.filter((c) => enabled[c.key] && !values[c.key].trim())
    if (missing.length > 0) {
      setError(`${missing.map((c) => c.label).join(', ')} 부품명을 입력하거나, 보유하지 않았다면 오른쪽 토글을 꺼주세요.`)
      return
    }

    // 켜져 있는(보유) 항목만 텍스트를 넘긴다. 꺼진 항목은 백엔드에서 "새로 구매"로 처리된다.
    const fields: Record<string, string> = {}
    CATEGORIES.forEach((c) => {
      fields[c.key] = enabled[c.key] ? values[c.key].trim() : ''
    })

    navigate('/owned-parts/confirm', {
      state: { fields, budgetKrw: Number(budget) },
    })
  }

  return (
    <div className="page owned-parts-page">
      <h1>🔧 보유 부품 기반 견적</h1>
      <p>이미 갖고 계신 부품을 입력하시면, 나머지 부족한 부품만 예산 내에서 추천해드립니다.</p>

      <div className="build-form">
        <div className="form-group">
          <label>예산 (원)</label>
          <input
            type="number"
            className="form-input"
            placeholder="예: 1500000"
            value={budget}
            onChange={(e) => setBudget(e.target.value)}
          />
        </div>

        {CATEGORIES.map((c) => (
          <div className="owned-part-row" key={c.key}>
            <span className="owned-part-label">{c.label}</span>
            <input
              type="text"
              className="form-input owned-part-input"
              placeholder={enabled[c.key] ? `보유 중인 ${c.label} 이름을 입력하세요` : '새로 구매합니다'}
              value={values[c.key]}
              disabled={!enabled[c.key]}
              onChange={(e) => handleValueChange(c.key, e.target.value)}
            />
            <button
              type="button"
              className={`toggle-switch ${enabled[c.key] ? 'on' : 'off'}`}
              role="switch"
              aria-checked={enabled[c.key]}
              aria-label={`${c.label} 보유 여부`}
              onClick={() => handleToggle(c.key, !enabled[c.key])}
            >
              <span className="toggle-switch-knob" />
            </button>
          </div>
        ))}

        {error && <div className="error">{error}</div>}

        <button type="button" className="submit-button" onClick={handleSubmit}>
          부품 확인
        </button>
      </div>
    </div>
  )
}
