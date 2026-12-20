import { useEffect, useRef, useState } from 'react'
import { suggestPlaces } from '../api'

export default function LocationInput({
  id,
  label,
  value,
  placeholder,
  onChange,
  onSelectCoords,
}) {
  const [suggestions, setSuggestions] = useState([])
  const [open, setOpen] = useState(false)
  const [activeIndex, setActiveIndex] = useState(-1)
  const skipFetchRef = useRef(false)
  const wrapperRef = useRef(null)
  const listboxId = `${id}-listbox`

  useEffect(() => {
    const handleOutside = (e) => {
      if (wrapperRef.current && !wrapperRef.current.contains(e.target)) {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', handleOutside)
    return () => document.removeEventListener('mousedown', handleOutside)
  }, [])

  useEffect(() => {
    if (skipFetchRef.current) {
      skipFetchRef.current = false
      return
    }
    if (!value || value.trim().length < 2) {
      return
    }
    const ctrl = new AbortController()
    const timer = setTimeout(async () => {
      try {
        const items = await suggestPlaces(value, ctrl.signal)
        setSuggestions(items)
        setActiveIndex(-1)
        setOpen(items.length > 0)
      } catch {
        // Ignore aborted or transient autocomplete errors
      }
    }, 280)
    return () => {
      clearTimeout(timer)
      ctrl.abort()
    }
  }, [value])

  const handleSelect = (item) => {
    skipFetchRef.current = true
    onChange(item.label)
    onSelectCoords({ lat: item.lat, lon: item.lon })
    setSuggestions([])
    setActiveIndex(-1)
    setOpen(false)
  }

  const handleKeyDown = (e) => {
    if (!open || suggestions.length === 0) return
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setActiveIndex((i) => (i + 1) % suggestions.length)
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActiveIndex((i) => (i <= 0 ? suggestions.length - 1 : i - 1))
    } else if (e.key === 'Enter' && activeIndex >= 0) {
      e.preventDefault()
      handleSelect(suggestions[activeIndex])
    } else if (e.key === 'Escape') {
      setOpen(false)
      setActiveIndex(-1)
    }
  }

  return (
    <div className="field autocomplete" ref={wrapperRef}>
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="text"
        value={value}
        placeholder={placeholder}
        autoComplete="off"
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={open && suggestions.length > 0}
        aria-controls={listboxId}
        onChange={(e) => {
          const next = e.target.value
          onChange(next)
          onSelectCoords(null)
          if (next.trim().length < 2) {
            setSuggestions([])
            setOpen(false)
          }
        }}
        onKeyDown={handleKeyDown}
        onFocus={() => suggestions.length > 0 && setOpen(true)}
        required
      />
      {open && suggestions.length > 0 && (
        <ul id={listboxId} role="listbox" className="suggestions-list">
          {suggestions.map((item, idx) => (
            <li
              key={`${item.lat}-${item.lon}-${idx}`}
              role="option"
              aria-selected={idx === activeIndex}
              className={idx === activeIndex ? 'active' : ''}
              onMouseDown={() => handleSelect(item)}
            >
              {item.label}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
