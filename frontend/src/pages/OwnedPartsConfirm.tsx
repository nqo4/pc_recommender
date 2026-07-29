import { useState, useEffect, useMemo } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import axios from 'axios'

const API_BASE = '/api/v1'

const CATEGORY_LABELS: Record<string, string> = {
  cpu: 'CPU', motherboard: '메인보드', gpu: 'GPU', ram: 'RAM',
  storage: '저장장치', psu: 'PSU', cooler: '쿨러', case: '케이스',
}
const CATEGORY_ORDER = ['cpu', 'motherboard', 'gpu', 'ram', 'storage', 'psu', 'cooler', 'case']

interface Candidate {
  id: number
  name: string
  confidence: number
  source: 'catalog' | 'discontinued'
}

interface FieldState {
  text: string                 // 지금 이 칸에서 검색 중인 부품명(재입력하면 바뀜)
  candidates: Candidate[]
  candidateIndex: number
  confirmed: Candidate | null
  showReinput: boolean
  reinputText: string
  loading: boolean
  noMoreCandidates: boolean
  errorMessage: string | null
}

function initialFieldState(text: string): FieldState {
  return {
    text, candidates: [], candidateIndex: 0, confirmed: null,
    showReinput: false, reinputText: '', loading: text.trim().length > 0,
    noMoreCandidates: false, errorMessage: null,
  }
}

export default function OwnedPartsConfirm() {
  const location = useLocation() as { state?: { fields?: Record<string, string>; budgetKrw?: number } }
  const navigate = useNavigate()

  const fields = location.state?.fields
  const budgetKrw = location.state?.budgetKrw

  // 이전 페이지 없이 이 주소로 바로 들어온 경우 방어
  useEffect(() => {
    if (!fields || !budgetKrw) {
      navigate('/owned-parts', { replace: true })
    }
  }, [fields, budgetKrw, navigate])

  const ownedKeys = useMemo(
    () => CATEGORY_ORDER.filter((k) => fields && fields[k] && fields[k].trim().length > 0),
    [fields]
  )
  const buyNewKeys = useMemo(
    () => CATEGORY_ORDER.filter((k) => !fields || !fields[k] || !fields[k].trim()),
    [fields]
  )

  const [states, setStates] = useState<Record<string, FieldState>>({})
  const [quoteLoading, setQuoteLoading] = useState(false)
  const [quoteError, setQuoteError] = useState<string | null>(null)
  const [quoteResult, setQuoteResult] = useState<any | null>(null)

  // 최초 진입 시 보유(owned) 항목만 한 번에 매칭 후보를 조회한다.
  useEffect(() => {
    if (!fields || !budgetKrw || ownedKeys.length === 0) return

    setStates(Object.fromEntries(ownedKeys.map((k) => [k, initialFieldState(fields[k])])))

    axios
      .post(`${API_BASE}/builds/from-owned-parts/resolve`, { ...fields, budget_krw: budgetKrw })
      .then((res) => {
        if (!res.data.success) return
        const resultFields = res.data.data.fields as Record<string, { candidates: Candidate[]; needs_scrape: boolean }>
        setStates((prev) => {
          const next = { ...prev }
          ownedKeys.forEach((k) => {
            const r = resultFields[k]
            next[k] = {
              ...next[k],
              loading: false,
              candidates: r?.candidates || [],
              noMoreCandidates: (r?.candidates || []).length === 0,
            }
          })
          return next
        })
      })
      .catch(() => {
        setStates((prev) => {
          const next = { ...prev }
          ownedKeys.forEach((k) => {
            next[k] = { ...next[k], loading: false, errorMessage: '검색 중 오류가 발생했습니다.' }
          })
          return next
        })
      })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const currentCandidate = (key: string): Candidate | null => {
    const s = states[key]
    if (!s) return null
    return s.candidates[s.candidateIndex] || null
  }

  const handleConfirm = (key: string) => {
    const candidate = currentCandidate(key)
    if (!candidate) return
    setStates((prev) => ({ ...prev, [key]: { ...prev[key], confirmed: candidate, showReinput: false } }))
  }

  const handleReject = (key: string) => {
    setStates((prev) => ({ ...prev, [key]: { ...prev[key], showReinput: true } }))
  }

  const handleReinputChange = (key: string, value: string) => {
    setStates((prev) => ({ ...prev, [key]: { ...prev[key], reinputText: value } }))
  }

  const handleResearch = async (key: string) => {
    const s = states[key]
    if (!s) return
    const typed = s.reinputText.trim()
    setStates((prev) => ({ ...prev, [key]: { ...prev[key], loading: true, errorMessage: null } }))

    if (typed) {
      // 새 부품명으로 다시 검색(빈 나머지 칸은 백엔드에서 무시된다).
      try {
        const res = await axios.post(`${API_BASE}/builds/from-owned-parts/resolve`, {
          [key]: typed, budget_krw: budgetKrw,
        })
        const r = res.data?.data?.fields?.[key]
        setStates((prev) => ({
          ...prev,
          [key]: {
            ...prev[key], text: typed, loading: false, showReinput: false, reinputText: '',
            candidates: r?.candidates || [], candidateIndex: 0,
            noMoreCandidates: (r?.candidates || []).length === 0,
          },
        }))
      } catch {
        setStates((prev) => ({ ...prev, [key]: { ...prev[key], loading: false, errorMessage: '검색 중 오류가 발생했습니다.' } }))
      }
      return
    }

    // 빈 칸으로 재검색 = 원래 입력한 이름으로, 아직 안 보여준 다음 후보를 보여준다.
    const nextIndex = s.candidateIndex + 1
    if (nextIndex < s.candidates.length) {
      setStates((prev) => ({
        ...prev,
        [key]: { ...prev[key], candidateIndex: nextIndex, loading: false, showReinput: false },
      }))
      return
    }

    // 로컬 후보를 다 봤으면 다나와에서 새로 찾아본다(명시적 트리거 — 자동 스크래핑 아님).
    try {
      const res = await axios.post(`${API_BASE}/builds/from-owned-parts/scrape`, { category: key, input: s.text })
      if (res.data.success && res.data.data.found) {
        const candidate: Candidate = res.data.data.candidate
        setStates((prev) => ({
          ...prev,
          [key]: {
            ...prev[key], loading: false, showReinput: false,
            candidates: [...prev[key].candidates, candidate],
            candidateIndex: prev[key].candidates.length,
          },
        }))
      } else {
        setStates((prev) => ({ ...prev, [key]: { ...prev[key], loading: false, noMoreCandidates: true } }))
      }
    } catch {
      setStates((prev) => ({ ...prev, [key]: { ...prev[key], loading: false, errorMessage: '다나와 검색 중 오류가 발생했습니다.' } }))
    }
  }

  const allConfirmed = ownedKeys.length === 0 || ownedKeys.every((k) => states[k]?.confirmed)

  const [monitorHz, setMonitorHz] = useState('144')
  const [upgradeLoading, setUpgradeLoading] = useState(false)
  const [upgradeMessage, setUpgradeMessage] = useState<string | null>(null)

  const handleGenerateQuote = async () => {
    if (!fields || !budgetKrw) return
    setQuoteLoading(true)
    setQuoteError(null)
    try {
      const payload: Record<string, any> = { budget_krw: budgetKrw }
      ownedKeys.forEach((k) => {
        const c = states[k].confirmed
        if (c) payload[k] = { source: c.source, id: c.id }
      })
      buyNewKeys.forEach((k) => {
        payload[k] = { source: 'buy_new' }
      })
      const res = await axios.post(`${API_BASE}/builds/from-owned-parts/confirm`, payload)
      if (res.data.success) {
        if (res.data.data.status !== 'ok' && res.data.data.status !== 'under_budget') {
          setQuoteError(res.data.data.message || '견적을 생성하지 못했습니다.')
        } else {
          setQuoteResult(res.data.data)
        }
      } else {
        setQuoteError(res.data.error || '견적 생성 실패')
      }
    } catch {
      setQuoteError('견적 생성 중 오류가 발생했습니다.')
    } finally {
      setQuoteLoading(false)
    }
  }

  // 업그레이드는 build_session_id가 있을 때만 가능하다(단종 부품이 섞이면 세션을 못 만듦).
  const handleUpgrade = async (type: 'frame' | 'ram' | 'storage') => {
    if (!quoteResult?.build_session_id) return
    setUpgradeLoading(true)
    setUpgradeMessage(null)
    try {
      const endpoint = type === 'frame' ? 'frame' : 'capacity'
      const body = type === 'frame' ? { monitor_refresh_rate_hz: parseInt(monitorHz) } : { target: type }
      const res = await axios.post(`${API_BASE}/builds/${quoteResult.build_session_id}/branch-b/${endpoint}/`, body)
      if (res.data.success) {
        setQuoteResult({ ...res.data.data, owned_categories: quoteResult.owned_categories })
        setUpgradeMessage('업그레이드를 적용했습니다.')
      } else {
        setUpgradeMessage(res.data.error?.message || res.data.error || '업그레이드 처리 실패')
      }
    } catch (err: any) {
      const errObj = err.response?.data?.error
      setUpgradeMessage((typeof errObj === 'string' ? errObj : errObj?.message) || '업그레이드 처리 중 오류가 발생했습니다.')
    } finally {
      setUpgradeLoading(false)
    }
  }

  if (!fields || !budgetKrw) return null

  // --- 최종 견적 화면(기존 견적 생성 결과와 동일한 마크업 패턴 재사용) ---
  if (quoteResult) {
    const hasSession = !!quoteResult.build_session_id
    // 세션이 있으면 _snapshot_to_response 모양(part.price_krw 그대로, owned_categories로 보유 여부 판단),
    // 없으면(단종 부품 포함) OwnedPartsConfirmView의 커스텀 모양(part.is_owned)을 그대로 쓴다.
    const isOwnedCategory = (key: string, part: any) =>
      hasSession ? (quoteResult.owned_categories || []).includes(key) : part.is_owned
    const totalOrCost = hasSession ? quoteResult.total_price_krw : quoteResult.to_buy_cost_krw
    const totalLabel = hasSession ? '총 견적 금액(보유 부품 포함 전체 가치)' : '총 구매 비용'

    return (
      <div className="page owned-parts-page">
        <h1>✅ 견적 생성 완료</h1>
        <div className="build-result">
          <div className="result-section">
            <h3>부품 목록</h3>
            <ul className="parts-list">
              {Object.entries(quoteResult.parts).map(([key, part]: [string, any]) => (
                <li key={key} className="part-item">
                  <strong>{CATEGORY_LABELS[key] || key}:</strong> {part.name}
                  {isOwnedCategory(key, part) && <span className="owned-badge">보유 중</span>}
                  {!isOwnedCategory(key, part) && part.price_krw != null && (
                    <span className="part-price">{part.price_krw.toLocaleString()} 원</span>
                  )}
                </li>
              ))}
            </ul>
          </div>

          <div className="result-section">
            <h3>{totalLabel}</h3>
            <p className="total-price">{totalOrCost?.toLocaleString()} 원</p>
            <p className="form-hint">
              예산 {quoteResult.budget_krw.toLocaleString()}원 중 {quoteResult.remaining_budget_krw.toLocaleString()}원 남았습니다.
            </p>
          </div>

          {hasSession ? (
            <div className="result-section">
              <h3>⬆️ 업그레이드 / 다운그레이드</h3>
              <div className="form-group" style={{ maxWidth: '200px', marginBottom: '0.75rem' }}>
                <label>모니터 주사율</label>
                <select className="form-input" value={monitorHz} onChange={(e) => setMonitorHz(e.target.value)}>
                  <option value="60">60Hz</option>
                  <option value="144">144Hz</option>
                  <option value="165">165Hz</option>
                  <option value="240">240Hz</option>
                </select>
              </div>
              <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                <button type="button" className="submit-button" style={{ width: 'auto' }} onClick={() => handleUpgrade('frame')} disabled={upgradeLoading}>
                  {upgradeLoading ? '처리 중...' : 'GPU 업그레이드(프레임 개선)'}
                </button>
                <button type="button" className="submit-button" style={{ width: 'auto' }} onClick={() => handleUpgrade('ram')} disabled={upgradeLoading}>
                  RAM 용량 업그레이드
                </button>
                <button type="button" className="submit-button" style={{ width: 'auto' }} onClick={() => handleUpgrade('storage')} disabled={upgradeLoading}>
                  저장장치 용량 업그레이드
                </button>
              </div>
              {upgradeMessage && <p className="form-hint">{upgradeMessage}</p>}
            </div>
          ) : (
            <div className="result-section">
              <p style={{ color: '#facc15' }}>ℹ️ {quoteResult.upgrade_unavailable_reason}</p>
            </div>
          )}

          {quoteResult.compatibility_report && (
            <div className="result-section">
              <h3>🔧 부품 호환성 확인</h3>
              <ul className="parts-list">
                {quoteResult.compatibility_report.map((c: any) => (
                  <li key={c.condition} className="part-item">
                    <span style={{ color: c.compatible ? '#4ade80' : '#f87171' }}>
                      {c.compatible ? '✅' : '❌'}
                    </span>{' '}
                    <strong>{c.condition}</strong> ({c.parts}): {c.detail}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>
    )
  }

  return (
    <div className="page owned-parts-page">
      <h1>해당 부품이 맞는지 확인해주세요</h1>

      <div className="build-form">
        {ownedKeys.map((key) => {
          const s = states[key]
          if (!s) return null
          const candidate = currentCandidate(key)
          return (
            <div className="confirm-row" key={key}>
              <div className="confirm-row-main">
                <span className="owned-part-label">{CATEGORY_LABELS[key]}</span>
                <span className="confirm-row-value">
                  {s.loading
                    ? '검색 중...'
                    : s.confirmed
                    ? `${s.confirmed.name} (확정됨)`
                    : candidate
                    ? candidate.name
                    : s.noMoreCandidates
                    ? '후보를 찾지 못했습니다'
                    : '--------'}
                </span>
                {!s.loading && !s.confirmed && candidate && (
                  <div className="confirm-buttons">
                    <button type="button" className="confirm-btn confirm-btn-v" onClick={() => handleConfirm(key)}>v</button>
                    <button type="button" className="confirm-btn confirm-btn-x" onClick={() => handleReject(key)}>x</button>
                  </div>
                )}
              </div>

              {s.errorMessage && <div className="error">{s.errorMessage}</div>}

              {!s.loading && !s.confirmed && s.showReinput && (
                <div className="confirm-reinput-row">
                  <input
                    type="text"
                    className="form-input"
                    placeholder="다시 입력 (비워두면 원래 입력한 이름으로 재검색)"
                    value={s.reinputText}
                    onChange={(e) => handleReinputChange(key, e.target.value)}
                  />
                  <button type="button" className="submit-button" style={{ width: 'auto' }} onClick={() => handleResearch(key)}>
                    재검색
                  </button>
                </div>
              )}

              {!s.loading && !s.confirmed && !candidate && s.noMoreCandidates && !s.showReinput && (
                <div className="confirm-reinput-row">
                  <input
                    type="text"
                    className="form-input"
                    placeholder="부품명을 다시 입력해주세요"
                    value={s.reinputText}
                    onChange={(e) => handleReinputChange(key, e.target.value)}
                  />
                  <button type="button" className="submit-button" style={{ width: 'auto' }} onClick={() => handleResearch(key)}>
                    재검색
                  </button>
                </div>
              )}
            </div>
          )
        })}

        {buyNewKeys.length > 0 && (
          <div className="result-section">
            <h3>새로 구매 예정</h3>
            <ul className="parts-list">
              {buyNewKeys.map((k) => (
                <li key={k} className="part-item">{CATEGORY_LABELS[k]}</li>
              ))}
            </ul>
          </div>
        )}

        {quoteError && <div className="error">{quoteError}</div>}

        <button
          type="button"
          className="submit-button"
          disabled={!allConfirmed || quoteLoading}
          onClick={handleGenerateQuote}
        >
          {quoteLoading ? '생성 중...' : '견적 생성'}
        </button>
      </div>
    </div>
  )
}
