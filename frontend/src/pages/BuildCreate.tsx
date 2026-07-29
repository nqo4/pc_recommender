import { useState, useEffect, useRef } from 'react'
import axios from 'axios'

interface SteamGame {
  app_id: string
  title: string
  platforms: {
    windows: boolean
    mac: boolean
    linux: boolean
  }
  release_date: string
  header_image: string
}

// [신설] 백엔드 apps/builds/services/budget.py의 NEGOTIATION_STAGE_LABELS와 대응.
// "포기할 옵션" 4가지를 사용자에게 보여줄 때 쓰는 라벨 + 설명.
const NEGOTIATION_STAGE_LABELS: Record<string, string> = {
  '감성RGB배제': '감성/RGB 옵션 포기',
  '핵심부품': '핵심 부품 다운그레이드',
  '규격다운사이징': '규격/사이즈 축소',
  '용량하향': '용량 하향(RAM/저장장치)',
}
const NEGOTIATION_STAGE_DESCRIPTIONS: Record<string, string> = {
  '감성RGB배제': 'RGB 없는 더 저렴한 쿨러로 바꿉니다.',
  '핵심부품': '추천 사양 하한 안에서 더 저렴한 CPU로 바꿉니다.',
  '규격다운사이징': '더 작은 메인보드, 수랭→공랭 전환 등으로 바꿉니다.',
  '용량하향': '추천 사양 하한 안에서 RAM/저장장치 용량을 줄입니다.',
}

// [신설] AI 종합 검수 결과의 category 값을 화면에 보여줄 한국어 라벨로 변환.
const PART_CATEGORY_LABELS: Record<string, string> = {
  cpu: 'CPU', gpu: 'GPU', motherboard: '메인보드', ram: 'RAM',
  storage: '저장장치', psu: 'PSU', cooler: '쿨러', case: '케이스',
}

interface SelectedGame {
  app_id: string
  title: string
  release_date?: string
  header_image?: string
}

interface UsageProfile {
  id: number
  code: string
  display_name: string
  description: string
}

export default function BuildCreate() {
  const [budget, setBudget] = useState('')
  const [gameQuery, setGameQuery] = useState('')
  const [searchResults, setSearchResults] = useState<SteamGame[]>([])
  const [selectedGames, setSelectedGames] = useState<SelectedGame[]>([])
  const [searchLoading, setSearchLoading] = useState(false)
  const [submitLoading, setSubmitLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [success, setSuccess] = useState<string | null>(null)
  const [result, setResult] = useState<any | null>(null)
  const [showDropdown, setShowDropdown] = useState(false)
  const searchContainerRef = useRef<HTMLDivElement>(null)
  const [diagnostics, setDiagnostics] = useState<any[]>([])

  // [v3.0 신설] 기능2/기능5-2: PC 용도(목적) — 게임 대신 또는 함께 선택 가능
  const [usageProfiles, setUsageProfiles] = useState<UsageProfile[]>([])
  const [selectedUsageProfileIds, setSelectedUsageProfileIds] = useState<number[]>([])

  // [v3.0 신설, SFR-007] 최소 견적 / 예산 내 최대 견적 두 카드
  const [quotes, setQuotes] = useState<{ minimum: any; budget_max: any | null } | null>(null)
  const [activeQuoteType, setActiveQuoteType] = useState<'minimum' | 'budget_max'>('minimum')
  const [quoteLoading, setQuoteLoading] = useState(false)
  
  const [location, setLocation] = useState('any')
  const [rgb, setRgb] = useState('any')
  const [cooling, setCooling] = useState('air')

  const [negotiateLoading, setNegotiateLoading] = useState(false)
  const [showNegotiateOptions, setShowNegotiateOptions] = useState(false)
  const [upgradeLoading, setUpgradeLoading] = useState(false)
  const [monitorHz, setMonitorHz] = useState('144')

  const [revertLoading, setRevertLoading] = useState(false)
  const [finalizeLoading, setFinalizeLoading] = useState(false)
  const [aiReviewLoading, setAiReviewLoading] = useState<string | null>(null)

  const API_BASE = '/api/v1'

  const proxyImage = (url: string): string => {
    if (!url) return ''
  const encoded = btoa(unescape(encodeURIComponent(url)))
    return `${API_BASE}/images/proxy/${encoded}`
}

  // [v3.0 신설] PC 용도 목록을 최초 1회 불러온다
  useEffect(() => {
    axios.get(`${API_BASE}/games/usage-profiles`)
      .then((response) => setUsageProfiles(response.data || []))
      .catch((err) => console.error('용도 목록 조회 실패:', err))
  }, [])

  const toggleUsageProfile = (id: number) => {
    setSelectedUsageProfileIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    )
  }

  // [신설] 드롭다운 바깥을 클릭하면 확실하게 닫는다 — 기존 onBlur+setTimeout 방식은
  // 타이밍에 따라 애매한 경우가 있어서, ref로 컨테이너 바깥 클릭을 직접 감지한다.
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (searchContainerRef.current && !searchContainerRef.current.contains(event.target as Node)) {
        setShowDropdown(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [])

  // 게임 검색 (debounce)
  useEffect(() => {
    if (!gameQuery.trim()) {
      setSearchResults([])
      return
    }

    const timer = setTimeout(async () => {
      setSearchLoading(true)
      try {
        const response = await axios.get(`${API_BASE}/games/search`, {
          params: { q: gameQuery }
        })
        console.log('API 응답:', response.data)

        if (response.data.success && response.data.data) {
          const dbGames = response.data.data.results || []
          const steamGames = response.data.data.steam_results || []
          
          const combinedResults = [
            ...dbGames.map((g: any) => ({
              app_id: g.steam_app_id,
              title: g.title,
              platforms: { windows: true, mac: false, linux: false },
              release_date: g.release_date || 'DB 등록',
              header_image: g.header_image || ''
            })),
            ...steamGames
          ]
          console.log('검색 결과:', combinedResults)
          setSearchResults(combinedResults)
        }
      } catch (err: any) {
        console.error('게임 검색 실패:', err)
        setSearchResults([])
      } finally {
        setSearchLoading(false)
      }
    }, 300)

    return () => clearTimeout(timer)
  }, [gameQuery])

  const handleAddGame = (game: SteamGame) => {
    if (!selectedGames.find(g => g.app_id === game.app_id)) {
      setSelectedGames([...selectedGames, { 
        app_id: game.app_id, 
        title: game.title,
        release_date: game.release_date,
        header_image: game.header_image
      }])
      setGameQuery('')
      setSearchResults([])
      setShowDropdown(false)
    }
  }

  const handleRemoveGame = (appId: string) => {
    setSelectedGames(selectedGames.filter(g => g.app_id !== appId))
  }

  // [신설] 예산 입력칸 세자리 콤마 표시 + 10만원 단위 증감 버튼.
  // type="number"는 콤마를 표시할 수 없어서 type="text"로 바꾸고, budget 상태 자체는
  // (기존 parseInt(budget) 등 다른 로직이 그대로 쓸 수 있게) 숫자만 있는 문자열로 유지한다.
  const formatWithCommas = (digitsOnly: string): string => {
    if (!digitsOnly) return ''
    return digitsOnly.replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  }
  const handleBudgetChange = (raw: string) => {
    setBudget(raw.replace(/[^\d]/g, ''))
  }
  const stepBudget = (deltaKrw: number) => {
    const current = parseInt(budget || '0', 10)
    const next = Math.max(current + deltaKrw, 0)
    setBudget(String(next))
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    
    if (!budget || (selectedGames.length === 0 && selectedUsageProfileIds.length === 0)) {
      setError('예산과 게임(또는 용도) 중 최소 하나를 선택해주세요.')
      return
    }

    setSubmitLoading(true)
    setError(null)
    setSuccess(null)
    setResult(null)
    setQuotes(null)

    try {
      // 옵션 값 변환 (프론트엔드 영어 → 백엔드 한국어)
      const placementMap: Record<string, string> = {
        'desk_top': '책상 위',
        'desk_under': '책상 아래',
        'mini_pc': '미니 PC',
        'any': '상관없음'
      }
      
      const rgbMap: Record<string, string> = {
        'flashy': '화려',
        'none': '없음',
        'any': '보통'
      }
      
      const coolingMap: Record<string, string> = {
        'water': '수랭',
        'air': '공랭'
      }

      const gameDataMap = Object.fromEntries(
        selectedGames.map(g => [g.app_id, {
          steam_app_id: g.app_id,
          title: g.title
        }])
      )
      
      const response = await axios.post(`${API_BASE}/builds/`, {
        budget_krw: parseInt(budget),
        game_ids: selectedGames.map(g => parseInt(g.app_id)),
        game_data: gameDataMap,
        usage_profile_ids: selectedUsageProfileIds,
        placement_option: placementMap[location] || '상관없음',
        rgb_option: rgbMap[rgb] || '보통',
        cooling_option: coolingMap[cooling] || '공랭'
      })

      if (response.data.success) {
        const data = response.data.data
        if (data.status === 'no_matching_product') {
          const hasDiagnostics = Array.isArray(data.diagnostics) && data.diagnostics.length > 0
          setDiagnostics(data.diagnostics || [])
          setResult(null)
          // [신설] 예전엔 백엔드가 보낸 실제 메시지를 무시하고 항상 똑같은 일반 문구로
          // 덮어써서, diagnostics가 없는 경우(예: 요구사양 자체를 못 정한 경우) 진짜
          // 이유가 화면에 안 나왔다(실사용자 지적) — 백엔드 메시지를 그대로 보여주고,
          // 진단 목록이 실제로 있을 때만 "아래에서 확인" 안내를 덧붙인다.
          const backendMessage = data.message || '조건에 맞는 부품 조합을 찾지 못했습니다.'
          setError(hasDiagnostics ? `${backendMessage} 아래에서 어느 조건 때문인지 확인해보세요.` : backendMessage)
        } else {
          setDiagnostics([])
          setResult(data)
          setQuotes(data.quotes || null)
          setActiveQuoteType('minimum')
          setSuccess('견적이 성공적으로 생성되었습니다!')
        }
      } else {
        setError(response.data.error || '견적 생성 실패')
      }
    } catch (err: any) {
      console.error('견적 생성 오류:', err)
      const errorMessage = err.response?.data?.error?.message || err.response?.data?.message || err.response?.data?.error || '견적 생성 중 오류가 발생했습니다'
      setError(typeof errorMessage === 'string' ? errorMessage : '견적 생성 중 오류가 발생했습니다')
    } finally {
      setSubmitLoading(false)
    }
  }
  // [v3.0 신설, SFR-007] 최소 견적/예산 내 최대 견적 카드 선택
  const handleSelectQuote = async (quoteType: 'minimum' | 'budget_max') => {
    if (!result?.build_session_id || quoteType === activeQuoteType) return
    setQuoteLoading(true)
    setError(null)
    try {
      const response = await axios.post(
        `${API_BASE}/builds/${result.build_session_id}/select-quote/`,
        { quote_type: quoteType }
      )
      if (response.data.success) {
        setResult(response.data.data)
        setActiveQuoteType(quoteType)
        setSuccess(quoteType === 'budget_max' ? '예산 내 최대 견적으로 전환했습니다.' : '최소 견적으로 전환했습니다.')
      } else {
        const err = response.data.error
        setError(typeof err === 'string' ? err : err?.message || '견적 전환 실패')
      }
    } catch (err: any) {
      const errObj = err.response?.data?.error
      const msg = typeof errObj === 'string' ? errObj : errObj?.message
      setError(msg || '견적 전환 중 오류가 발생했습니다')
    } finally {
      setQuoteLoading(false)
    }
  }

  const handleNegotiate = async (stage?: string) => {
  if (!result?.build_session_id) return
  setNegotiateLoading(true)
  setError(null)
  try {
    const response = await axios.post(
      `${API_BASE}/builds/${result.build_session_id}/branch-a/negotiate/`,
      stage ? { stage } : {}
    )
    if (response.data.success) {
      setResult(response.data.data)
      setShowNegotiateOptions(false)
      setSuccess(stage ? `"${NEGOTIATION_STAGE_LABELS[stage]}"을(를) 적용했습니다.` : '예산에 맞춰 부품을 조정했습니다.')
    } else {
      setError(response.data.error || '타협 처리 실패')
    }
  } catch (err: any) {
    setError(err.response?.data?.error?.message || '타협 처리 중 오류가 발생했습니다')
  } finally {
    setNegotiateLoading(false)
  }
  }

  // [신설] 4.1 "금액 추가" — 지금 견적 금액을 그대로 새 예산으로 받아들이고 최종 확정 상태로 만든다.
  const handleAddBudget = async () => {
  if (!result?.build_session_id) return
  setNegotiateLoading(true)
  setError(null)
  try {
    const response = await axios.post(`${API_BASE}/builds/${result.build_session_id}/branch-a/add-budget/`)
    if (response.data.success) {
      setResult(response.data.data)
      setShowNegotiateOptions(false)
      setSuccess('예산을 늘려 이 견적을 그대로 확정했습니다.')
    } else {
      setError(response.data.error || '금액 추가 처리 실패')
    }
  } catch (err: any) {
    setError(err.response?.data?.error?.message || '금액 추가 처리 중 오류가 발생했습니다')
  } finally {
    setNegotiateLoading(false)
  }
}

const handleUpgrade = async (type: 'frame' | 'ram' | 'storage') => {
  if (!result?.build_session_id) return
  setUpgradeLoading(true)
  setError(null)
  try {
    const endpoint = type === 'frame' ? 'frame' : 'capacity'
    const body = type === 'frame' ? { monitor_refresh_rate_hz: parseInt(monitorHz) } : { target: type }
    const response = await axios.post(
      `${API_BASE}/builds/${result.build_session_id}/branch-b/${endpoint}/`,
      body
    )
    if (response.data.success) {
      const data = response.data.data
      setResult(data)
      // [신설] 예전엔 성공했을 때 항상 "업그레이드를 적용했습니다"라는 똑같은 문구만
      // 보여줘서, GPU 업그레이드가 실제로 됐는지·개선폭이 얼마인지·아니면 애초에
      // "이미 충분해서 업그레이드 안 함"인지 구분이 안 됐다(실사용자 요청으로 개선).
      if (data.action_taken === 'gpu_upgraded') {
        const pct = data.fps_improvement_pct
        const before = data.fps_before?.fps
        const after = data.fps_after?.fps
        setSuccess(
          pct != null && before != null && after != null
            ? `GPU를 업그레이드했습니다 (예상 프레임 ${pct}% 향상: ${before} → ${after}fps)`
            : 'GPU를 업그레이드했습니다.'
        )
      } else if (data.action_taken === 'none' && data.message) {
        // 업그레이드가 "실패"한 게 아니라 "필요 없어서 안 한 것"이므로 에러가 아니라
        // 안내 메시지로 보여준다(개선폭도 있으면 같이 표시).
        const pct = data.fps_improvement_pct
        setSuccess(pct != null ? `${data.message} (개선폭 ${pct}%)` : data.message)
      } else {
        setSuccess('업그레이드를 적용했습니다.')
      }
    } else {
      setError(response.data.error?.message || response.data.error || '업그레이드 처리 실패')
    }
  } catch (err: any) {
    const errObj = err.response?.data?.error
    const msg = typeof errObj === 'string' ? errObj : errObj?.message
    setError(msg || '업그레이드 처리 중 오류가 발생했습니다')
  } finally {
    setUpgradeLoading(false)
  }
}

const handleRevert = async () => {
  if (!result?.build_session_id) return
  setRevertLoading(true)
  setError(null)
  try {
    const response = await axios.post(`${API_BASE}/builds/${result.build_session_id}/revert/`)
    if (response.data.success) {
      setResult(response.data.data)
      setSuccess('이전 견적으로 되돌렸습니다.')
    } else {
      const err = response.data.error
      setError(typeof err === 'string' ? err : err?.message || '되돌리기 실패')
    }
  } catch (err: any) {
    const errObj = err.response?.data?.error
    const msg = typeof errObj === 'string' ? errObj : errObj?.message
    setError(msg || '되돌리기 중 오류가 발생했습니다')
  } finally {
    setRevertLoading(false)
  }
}

// [신설] AI 종합 검수 결과에서 사용자가 "제안 적용" 또는 "그대로 유지"를 선택했을 때 호출한다.
const handleApplyAIReview = async (category: string, choice: 'upgrade' | 'downgrade' | 'keep') => {
  if (!result?.build_session_id) return
  setAiReviewLoading(category)
  setError(null)
  try {
    const response = await axios.post(
      `${API_BASE}/builds/${result.build_session_id}/ai-review/apply/`,
      { category, choice }
    )
    if (response.data.success) {
      setResult(response.data.data)
      setSuccess(choice === 'keep' ? '그대로 유지하기로 확인했습니다.' : '제안을 적용했습니다.')
    } else {
      const err = response.data.error
      setError(typeof err === 'string' ? err : err?.message || 'AI 검수 반영 실패')
    }
  } catch (err: any) {
    const errObj = err.response?.data?.error
    const msg = typeof errObj === 'string' ? errObj : errObj?.message
    setError(msg || 'AI 검수 반영 중 오류가 발생했습니다')
  } finally {
    setAiReviewLoading(null)
  }
}

const handleFinalize = async () => {
  if (!result?.build_session_id) return
  setFinalizeLoading(true)
  setError(null)
  try {
    const response = await axios.post(`${API_BASE}/builds/${result.build_session_id}/finalize/`)
    if (response.data.success) {
      setResult(response.data.data)
      setSuccess('견적이 최종 확정되었습니다!')
    } else {
      const err = response.data.error
      setError(typeof err === 'string' ? err : err?.message || '확정 실패')
    }
  } catch (err: any) {
    const errObj = err.response?.data?.error
    const msg = typeof errObj === 'string' ? errObj : errObj?.message
    setError(msg || '확정 중 오류가 발생했습니다')
  } finally {
    setFinalizeLoading(false)
  }
}
  

  return (
    <div className="page">
      <h1>견적 생성</h1>
      <p style={{ color: '#888', marginBottom: '2rem' }}>
        예산과 게임, 선호도를 입력하여 최적의 PC 사양을 추천받으세요.
      </p>

      <form onSubmit={handleSubmit} className="build-form">
        <div className="form-group">
          <label>예산 (원)</label>
          <div className="budget-input-wrapper">
            <input
              type="text"
              inputMode="numeric"
              className="form-input budget-input"
              placeholder="예: 1,500,000"
              value={formatWithCommas(budget)}
              onChange={(e) => handleBudgetChange(e.target.value)}
            />
            <div className="budget-stepper">
              <button type="button" onClick={() => stepBudget(100000)} aria-label="예산 10만원 증가">▲</button>
              <button type="button" onClick={() => stepBudget(-100000)} aria-label="예산 10만원 감소">▼</button>
            </div>
          </div>
        </div>

        <div className="form-group" ref={searchContainerRef}>
          <label>구동하고자 하는 게임 (자연어 검색)</label>
          <div className="game-search-container">
            <input
              type="text"
              className="form-input game-search-input"
              placeholder="게임 이름을 입력하세요 (예: ELDEN RING, 배틀그라운드)"
              value={gameQuery}
              onChange={(e) => {
                setGameQuery(e.target.value)
                setShowDropdown(true)
              }}
              onFocus={() => setShowDropdown(true)}
              onBlur={() => setTimeout(() => setShowDropdown(false), 200)}
              autoComplete="off"
            />
            {searchLoading && <span className="search-loading">검색 중...</span>}
          </div>

          {searchResults.length > 0 && showDropdown && (
            <div className="search-results-dropdown" style={{ display: 'block' }}>
              {searchResults.map((game) => {
                const proxyUrl = proxyImage(game.header_image)
                return (
                  <div
                    key={game.app_id}
                    className="search-result-item"
                    onClick={() => handleAddGame(game)}
                  >
                    {game.header_image ? (
                      <img 
                        src={proxyUrl} 
                        alt={game.title}
                        className="game-thumbnail"
                        crossOrigin="anonymous"
                        onError={(e) => {
                          e.currentTarget.style.display = 'none'
                        }}
                      />
                    ) : (
                      <div className="game-thumbnail-placeholder">
                        🎮
                      </div>
                    )}
                    <div className="result-info">
                      <div className="result-header">
                        <span className="result-title">{game.title}</span>
                        {game.release_date === 'DB 등록' && (
                          <span className="db-badge">DB 등록</span>
                        )}
                      </div>
                      <div className="result-meta">
                        <span className="result-platform">
                          {game.platforms.windows ? '🪟 Windows' : ''}
                          {game.platforms.mac ? ' 🍎 Mac' : ''}
                          {game.platforms.linux ? ' 🐧 Linux' : ''}
                        </span>
                      </div>
                    </div>
                  </div>
                )
              })}
            </div>
          )}

          {selectedGames.length > 0 && (
            <div className="selected-games">
              {selectedGames.map((game) => (
                <div key={game.app_id} className="selected-game">
                  <span>{game.title}</span>
                  <button type="button" onClick={() => handleRemoveGame(game.app_id)}>
                    ×
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="form-group">
          <label>PC 용도(목적) — 게임 대신 또는 함께 선택 가능</label>
          <div className="checkbox-group" style={{ display: 'flex', flexWrap: 'wrap', gap: '0.75rem' }}>
            {usageProfiles.map((profile) => (
              <label
                key={profile.id}
                className={`checkbox-label ${selectedUsageProfileIds.includes(profile.id) ? 'selected' : ''}`}
                title={profile.description}
              >
                <input
                  type="checkbox"
                  checked={selectedUsageProfileIds.includes(profile.id)}
                  onChange={() => toggleUsageProfile(profile.id)}
                />
                {profile.display_name}
              </label>
            ))}
          </div>
          <p className="form-hint">게임과 용도를 함께 선택하면 두 요구사양 중 더 높은 쪽 기준으로 견적을 만듭니다.</p>
        </div>

        <div className="form-group">
          <label>PC 배치할 위치</label>
          <div className="radio-group">
            <label className={`radio-label ${location === 'desk_top' ? 'selected' : ''}`}>
              <input
                type="radio"
                name="location"
                value="desk_top"
                checked={location === 'desk_top'}
                onChange={(e) => setLocation(e.target.value)}
              />
              책상 위
            </label>
            <label className={`radio-label ${location === 'desk_under' ? 'selected' : ''}`}>
              <input
                type="radio"
                name="location"
                value="desk_under"
                checked={location === 'desk_under'}
                onChange={(e) => setLocation(e.target.value)}
              />
              책상 아래
            </label>
            <label className={`radio-label ${location === 'mini_pc' ? 'selected' : ''}`}>
              <input
                type="radio"
                name="location"
                value="mini_pc"
                checked={location === 'mini_pc'}
                onChange={(e) => setLocation(e.target.value)}
              />
              미니 PC
            </label>
            <label className={`radio-label ${location === 'any' ? 'selected' : ''}`}>
              <input
                type="radio"
                name="location"
                value="any"
                checked={location === 'any'}
                onChange={(e) => setLocation(e.target.value)}
              />
              상관 없음
            </label>
          </div>
        </div>

        <div className="form-group">
          <label>RGB 선호도</label>
          <div className="radio-group">
            <label className={`radio-label ${rgb === 'flashy' ? 'selected' : ''}`}>
              <input
                type="radio"
                name="rgb"
                value="flashy"
                checked={rgb === 'flashy'}
                onChange={(e) => setRgb(e.target.value)}
              />
              화려
            </label>
            <label className={`radio-label ${rgb === 'none' ? 'selected' : ''}`}>
              <input
                type="radio"
                name="rgb"
                value="none"
                checked={rgb === 'none'}
                onChange={(e) => setRgb(e.target.value)}
              />
              없음
            </label>
            <label className={`radio-label ${rgb === 'any' ? 'selected' : ''}`}>
              <input
                type="radio"
                name="rgb"
                value="any"
                checked={rgb === 'any'}
                onChange={(e) => setRgb(e.target.value)}
              />
              상관없음
            </label>
          </div>
        </div>

        <div className="form-group">
          <label>냉각 옵션</label>
          <div className="radio-group">
            <label className={`radio-label ${cooling === 'water' ? 'selected' : ''}`}>
              <input
                type="radio"
                name="cooling"
                value="water"
                checked={cooling === 'water'}
                onChange={(e) => setCooling(e.target.value)}
              />
              수랭
            </label>
            <label className={`radio-label ${cooling === 'air' ? 'selected' : ''}`}>
              <input
                type="radio"
                name="cooling"
                value="air"
                checked={cooling === 'air'}
                onChange={(e) => setCooling(e.target.value)}
              />
              공랭
            </label>
          </div>
        </div>

        {error && <div className="error">{error}</div>}
        {diagnostics.length > 0 && (
          <div className="diagnostics-report">
            <h3>⚠️ 매칭 실패 원인</h3>
            <ul className="parts-list">
              {diagnostics.map((d) => (
                <li key={d.reason_code} className="part-item">
                  {d.reason_label} — <strong>{d.count}건</strong> 탈락
                </li>
              ))}
            </ul>
          </div>
        )}
        {success && <div className="success">{success}</div>}

        <button
          type="submit"
          className="submit-button"
          disabled={submitLoading || !budget || (selectedGames.length === 0 && selectedUsageProfileIds.length === 0)}
        >
          {submitLoading ? '생성 중...' : '견적 생성'}
        </button>
      </form>

      {result && (
        <div className="build-result">
          <h2>📊 생성된 견적</h2>
          <div className="result-section">
            <h3>예산</h3>
            <p>{result.budget_krw?.toLocaleString()} 원</p>
          </div>

          <div className="result-section">
            <h3>선택된 게임</h3>
            <ul className="parts-list">
              {selectedGames.map((game) => (
                <li key={game.app_id} className="part-item">
                  {game.title}
                </li>
              ))}
              {selectedGames.length === 0 && <li className="part-item">선택한 게임 없음</li>}
            </ul>
          </div>

          {selectedUsageProfileIds.length > 0 && (
            <div className="result-section">
              <h3>선택된 용도</h3>
              <ul className="parts-list">
                {usageProfiles
                  .filter((p) => selectedUsageProfileIds.includes(p.id))
                  .map((p) => (
                    <li key={p.id} className="part-item">
                      {p.display_name}
                    </li>
                  ))}
              </ul>
            </div>
          )}

          {quotes && quotes.budget_max && (
            <div className="result-section">
              <h3>💳 견적 비교</h3>
              <div className="quote-cards">
                <div className={`quote-card ${activeQuoteType === 'minimum' ? 'active' : ''}`}>
                  {activeQuoteType === 'minimum' && <span className="quote-card-badge">현재 선택됨</span>}
                  <span className="quote-card-label">{quotes.minimum.label || '최소 견적'}</span>
                  <span className="quote-card-price">{quotes.minimum.total_price_krw?.toLocaleString()} 원</span>
                  <button
                    type="button"
                    className="submit-button"
                    onClick={() => handleSelectQuote('minimum')}
                    disabled={quoteLoading || activeQuoteType === 'minimum'}
                  >
                    {activeQuoteType === 'minimum' ? '선택됨' : '이 견적 선택'}
                  </button>
                </div>
                <div className={`quote-card ${activeQuoteType === 'budget_max' ? 'active' : ''}`}>
                  {activeQuoteType === 'budget_max' && <span className="quote-card-badge">현재 선택됨</span>}
                  <span className="quote-card-label">{quotes.budget_max.label || '예산 내 최대 견적'}</span>
                  <span className="quote-card-price">{quotes.budget_max.total_price_krw?.toLocaleString()} 원</span>
                  <button
                    type="button"
                    className="submit-button"
                    onClick={() => handleSelectQuote('budget_max')}
                    disabled={quoteLoading || activeQuoteType === 'budget_max'}
                  >
                    {activeQuoteType === 'budget_max' ? '선택됨' : '이 견적 선택'}
                  </button>
                </div>
              </div>
              <p className="form-hint">예산 안에서 더 높은 사양으로 구성한 견적입니다. 선택하면 아래 부품 목록이 그 구성으로 바뀝니다.</p>
            </div>
          )}

          <div className="result-section">
            <h3>부품 목록</h3>
            <ul className="parts-list">
              {result.parts && Object.entries(result.parts)
                .filter(([, part]: [string, any]) => part != null)
                .map(([type, part]: [string, any]) => (
                <li key={type} className="part-item">
                  <strong>{type}:</strong> {part.name}
                  {part.price_krw != null && <span className="part-price">{part.price_krw.toLocaleString()} 원</span>}
                </li>
              ))}
            </ul>
          </div>

          <div className="result-section">
            <h3>총 비용</h3>
            <p className="total-price">{result.total_price_krw?.toLocaleString()} 원</p>
          </div>

          {result.explanation_text && (
          <div className="result-section">
            <h3>💬 AI 해설</h3>
            <p>{result.explanation_text}</p>
          </div>
        )}

        {result.negotiation_log && result.negotiation_log.length > 0 && (
          <div className="result-section">
            <h3>🔄 타협 내역</h3>
            <ul className="parts-list">
              {result.negotiation_log.map((log: any, i: number) => (
                <li key={i} className="part-item">
                  [{log.step}] {log.changed_part}: {log.from} → {log.to}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* [신설, 2026.07 실사용자 요청] 반필수(critical) 이슈가 자동으로 반영된 내역을
            투명하게 보여준다 — "왜 이 부품이 예상보다 좋은 게 들어있지?"에 대한 설명. */}
        {result.ai_auto_applied_changes && result.ai_auto_applied_changes.length > 0 && (
          <div className="result-section">
            <p style={{ color: '#4ade80' }}>
              ✅ 이 견적은 AI 검수를 거쳐 아래 부품이 자동으로 반영된 상태입니다(그대로 사용하셔도 됩니다):
            </p>
            <ul className="parts-list">
              {result.ai_auto_applied_changes.map((change: any) => (
                <li key={change.category} className="part-item">
                  <strong>{PART_CATEGORY_LABELS[change.category] || change.category}:</strong>{' '}
                  {change.from} → {change.to}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* [신설] AI 종합 검수 결과 — 매 견적 생성/업그레이드마다 자동으로 실행된 결과를 보여준다. */}
        {result.ai_review_status === 'not_reviewed' && (
          <div className="result-section">
            <p style={{ color: '#facc15' }}>🔍 AI 종합 검수를 진행하지 못했습니다(일시적 오류일 수 있어요). 최종 확정 전에 다시 시도해주세요.</p>
          </div>
        )}
        {result.ai_review_status === 'no_issues' && (
          <div className="result-section">
            <p style={{ color: '#4ade80' }}>🔍 AI 종합 검수 결과, 특별히 지적할 부분이 없습니다.</p>
          </div>
        )}
        {result.ai_review_feedback && result.ai_review_feedback.length > 0 && (
          <div className="result-section">
            <h3>🔍 AI 종합 검수</h3>
            <p className="form-hint">이 견적은 이미 구동에 문제없는 상태입니다 — 아래는 더 좋게 만들 수 있는 선택 사항입니다.</p>
            {result.ai_review_feedback.filter((issue: any) => issue?.options).map((issue: any) => (
              <div key={issue.category} style={{ marginTop: '0.75rem', paddingTop: '0.75rem', borderTop: '1px solid #4a5a80' }}>
                <p>
                  <strong>{PART_CATEGORY_LABELS[issue.category] || issue.category}</strong>: {issue.description}
                </p>
                <p className="form-hint">현재: {issue.current_part?.name} ({issue.current_part?.price_krw?.toLocaleString()}원)</p>
                <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                  {issue.options?.upgrade && (
                    <button
                      type="button"
                      className="submit-button"
                      onClick={() => handleApplyAIReview(issue.category, 'upgrade')}
                      disabled={aiReviewLoading === issue.category}
                    >
                      성능 우선 → {issue.options.upgrade.name} ({issue.options.upgrade.price_krw?.toLocaleString()}원)
                    </button>
                  )}
                  {issue.options?.downgrade && (
                    <button
                      type="button"
                      className="submit-button"
                      onClick={() => handleApplyAIReview(issue.category, 'downgrade')}
                      disabled={aiReviewLoading === issue.category}
                    >
                      가성비 우선 → {issue.options.downgrade.name} ({issue.options.downgrade.price_krw?.toLocaleString()}원)
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}

        <div className="result-section" style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
          <button
            type="button"
            className="submit-button"
            onClick={handleRevert}
            disabled={revertLoading || result.status === 'completed'}
          >
            {revertLoading ? '되돌리는 중...' : '↩️ 이전 견적으로 되돌리기'}
          </button>
          <button
            type="button"
            className="submit-button"
            onClick={handleFinalize}
            disabled={finalizeLoading || result.status === 'completed' || result.ai_review_status === 'not_reviewed'}
            title={result.ai_review_status === 'not_reviewed' ? 'AI 종합 검수를 먼저 완료해야 확정할 수 있습니다.' : undefined}
          >
            {finalizeLoading ? '확정 중...' : '✅ 최종 확정'}
          </button>
        </div>
        {result.ai_review_status === 'not_reviewed' && result.status !== 'completed' && (
          <p className="form-hint" style={{ color: '#facc15' }}>⚠️ AI 종합 검수가 끝나야 최종 확정 버튼이 활성화됩니다.</p>
        )}

        {result.status === 'completed' && (
          <p style={{ color: '#4ade80' }}>✅ 이 견적은 최종 확정되었습니다.</p>
        )}

        {result.status === 'over_budget' && (
          <div className="result-section">
            <p style={{ color: '#f87171' }}>
              예산을 {result.shortfall_krw?.toLocaleString()}원 초과했습니다.
            </p>

            {!showNegotiateOptions ? (
              <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                <button
                  type="button"
                  className="submit-button"
                  onClick={() => setShowNegotiateOptions(true)}
                  disabled={negotiateLoading}
                >
                  포기할 옵션 선택
                </button>
                <button
                  type="button"
                  className="submit-button"
                  onClick={handleAddBudget}
                  disabled={negotiateLoading}
                >
                  {negotiateLoading ? '처리 중...' : '금액 추가'}
                </button>
              </div>
            ) : (
              <div>
                <p className="form-hint">어떤 부분을 포기하고 예산에 맞출지 하나 골라주세요.</p>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
                  {Object.keys(NEGOTIATION_STAGE_LABELS).map((stage) => (
                    <button
                      key={stage}
                      type="button"
                      className="submit-button"
                      style={{ textAlign: 'left' }}
                      onClick={() => handleNegotiate(stage)}
                      disabled={negotiateLoading}
                    >
                      <strong>{NEGOTIATION_STAGE_LABELS[stage]}</strong>
                      <div style={{ fontSize: '0.85em', opacity: 0.85, fontWeight: 'normal' }}>
                        {NEGOTIATION_STAGE_DESCRIPTIONS[stage]}
                      </div>
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  className="submit-button"
                  style={{ marginTop: '0.5rem', background: 'transparent' }}
                  onClick={() => setShowNegotiateOptions(false)}
                  disabled={negotiateLoading}
                >
                  ← 뒤로
                </button>
              </div>
            )}
          </div>
        )}

        {result.status === 'under_budget' && (
          <div className="result-section">
            {result.action_taken === 'none' && result.message && (
              <p style={{ color: '#facc15' }}>
                ℹ️ {result.message}
                {result.fps_improvement_pct != null && ` (개선폭 ${result.fps_improvement_pct}%)`}
              </p>
            )}
            <p style={{ color: '#4ade80' }}>
              예산이 {result.remaining_budget_krw?.toLocaleString()}원 남았습니다.
            </p>
            <div className="form-group" style={{ maxWidth: '200px', marginBottom: '0.75rem' }}>
              <label>모니터 주사율</label>
              <select
                className="form-input"
                value={monitorHz}
                onChange={(e) => setMonitorHz(e.target.value)}
              >
                <option value="60">60Hz</option>
                <option value="144">144Hz</option>
                <option value="165">165Hz</option>
                <option value="240">240Hz</option>
              </select>
            </div>
            <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
              <button type="button" className="submit-button" onClick={() => handleUpgrade('frame')} disabled={upgradeLoading}>
                {upgradeLoading ? '처리 중...' : 'GPU 업그레이드(프레임 개선)'}
              </button>
              <button type="button" className="submit-button" onClick={() => handleUpgrade('ram')} disabled={upgradeLoading}>
                RAM 용량 업그레이드
              </button>
              <button type="button" className="submit-button" onClick={() => handleUpgrade('storage')} disabled={upgradeLoading}>
                저장장치 용량 업그레이드
              </button>
            </div>
          </div>
        )}

        {result.compatibility_report && (
            <div className="result-section">
              <h3>🔧 부품 호환성 확인</h3>
              <ul className="parts-list">
                {result.compatibility_report.map((c: any) => (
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
      )}
    </div>
  )
}