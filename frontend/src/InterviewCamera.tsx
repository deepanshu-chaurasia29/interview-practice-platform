import { useCallback, useEffect, useRef, useState } from 'react'

export function useInterviewCamera() {
  const [stream, setStream] = useState<MediaStream | null>(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const current = useRef<MediaStream | null>(null)
  const request = useRef(0)

  const release = useCallback(() => {
    request.current++
    current.current?.getTracks().forEach(track => track.stop())
    current.current = null
  }, [])
  const stop = useCallback(() => {
    release()
    setStream(null)
    setPending(false)
    setError('')
  }, [release])
  useEffect(() => {
    window.addEventListener('pagehide', stop)
    return () => {
      window.removeEventListener('pagehide', stop)
      release()
    }
  }, [release, stop])

  async function start() {
    const token = ++request.current
    setPending(true)
    setError('')
    try {
      const media = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user' }, audio: false })
      if (token !== request.current) {
        media.getTracks().forEach(track => track.stop())
        return
      }
      current.current = media
      media.getVideoTracks()[0]?.addEventListener('ended', () => {
        if (current.current !== media) return
        stop()
        setError('Camera disconnected. Reconnect it and try again.')
      }, { once: true })
      setStream(media)
    } catch (err) {
      if (token !== request.current) return
      const denied = err instanceof DOMException && err.name === 'NotAllowedError'
      setError(denied ? 'Camera access was denied. Allow it in your browser or continue with voice only.' : 'Camera unavailable. Check the device and try again, or continue with voice only.')
    } finally {
      if (token === request.current) setPending(false)
    }
  }
  return { stream, pending, error, start, stop }
}

export function CameraPreview({ stream }: { stream: MediaStream }) {
  const video = useRef<HTMLVideoElement>(null)
  useEffect(() => {
    const element = video.current
    if (!element) return
    element.srcObject = stream
    return () => { element.srcObject = null }
  }, [stream])
  return <video className="self-view" ref={video} autoPlay playsInline muted aria-label="Your camera preview"/>
}

