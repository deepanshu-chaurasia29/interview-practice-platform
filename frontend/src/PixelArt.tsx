import { useLayoutEffect, useRef } from 'react'

export type Art = 'folder' | 'roast' | 'improve' | 'interview' | 'buddy' | 'logo'
const ink = '#20201d'
const sprites: Record<Exclude<Art, 'folder'>, string[]> = {
  roast: [
    '        ##      ', '        #r#     ', '       ##rr#    ', '      ##orr##   ',
    '   ## #rooor#   ', '  #r###rooorr#  ', '  #rrrroooyor#  ', ' #oroooooyyor## ',
    ' #rooooyyyyyoor#', '#rooyyyywyyyorr#', '#rooyyywwwyyorr#', '#rooyywwwyyyor# ',
    ' ##ooyyyyyyoor# ', '  ##ooyyyyoor#  ', '    ###ooor##   ', '       ####     ',
  ],
  improve: [
    '        ##       ', '        #y#      ', '       #yy#      ', '       #wy#   #  ',
    '      #wwyy# #y# ', '     #wwwwy#  #  ', '   ##wwwwwyy##   ', ' ##ywwwwwwwyyy## ',
    '#ywwwwwwwwwyyyyy#',' ##ywwwwwwwyyy## ', '   ##ywwwyy###   ', '     #wwyy#      ',
    '  #   #wy#       ', ' #y#   #y#       ', '  #    #y#       ', '        #        ',
  ],
  interview: [
    '      #####     ', '    ##llvvv##   ', '    #lhhhlvv#   ', '    #lhlllvv#   ',
    '    #lh##lvv#   ', '    #lhlllvv#   ', '    #lh##lvv#   ', ' #  #lllllvv#  #',
    ' #v #lllvvvv# v#', ' #v# ##vvv## #v#', ' #vv#  ###  #vv#', '  #vv##   ##vv# ',
    '   ##vvvvvvv##  ', '     ###v###    ', '       #v#      ', '     ###v###    ',
    '    #lllllvv#   ', '    #########   ',
  ],
  buddy: [
    '    ########    ', '  ##yyyyyyyy##  ', ' #yyyyyyyyyyyy# ', ' #yyyyyyyyyyyy# ',
    '#yyyyyyyyyyyyyy#', '#yyy##yyyy##yyy#', '#yyy##yyyy##yyy#', '#yyyyyyyyyyyyyy#',
    '#yooyyyyyyyyooy#', '#yyyy#yyyy#yyyy#', ' #yyyy####yyyy# ', ' #yyyyyyyyyyyy# ',
    '  ##yyyyyyyy##  ', '    ########    ',
  ],
  logo: [
    '  ##########  ', ' ##yyyyyyyy## ', '##yyyyyyyyyy##', '#yyyyyyyyyyyy#',
    '#yyy##yy##yyy#', '#yyy##yy##yyy#', '#yyyyyyyyyyyy#', '#yyyy####yyyy#',
    '##yyyyyyyyyy##', ' ##yyy####### ', '  #yy##       ', '  ###         ',
  ],
}
const palette: Record<string, string> = { '#': ink, y: '#ffce45', w: '#fff3a4', r: '#ff5734', o: '#ff963e', l: '#bda1ff', v: '#8563d0', h: '#e7dcff' }

function sprite(context: CanvasRenderingContext2D, type: Exclude<Art, 'folder'>, x = 0, y = 0, scale = 1) {
  sprites[type].forEach((row, j) => [...row].forEach((c, i) => {
    if (palette[c]) {
      context.fillStyle = palette[c]
      context.fillRect(x + i * scale, y + j * scale, scale, scale)
    }
  }))
}

function folder(c: CanvasRenderingContext2D) {
  const rect = (x: number, y: number, w: number, h: number, color: string) => {
    c.fillStyle = color
    c.fillRect(x, y, w, h)
  }
  const poly = (points: number[][], color: string) => {
    c.beginPath()
    points.forEach(([x, y], i) => i === 0 ? c.moveTo(x, y) : c.lineTo(x, y))
    c.closePath()
    c.fillStyle = color
    c.fill()
  }
  // Draw on a small integer grid so every edge stays crisp as the artwork scales.
  for (let y = 0; y < 7; y++) for (let x = 0; x < 51; x++) {
    if (x + y > 3 && x < 49 - y / 2 && (x + y) % 2 === 0) rect(36 + 3 * x, 99 + 2 * y, 2, 1, '#b5ac97')
  }
  poly([[45,48],[51,48],[51,42],[78,42],[78,45],[82,45],[82,48],[157,48],[157,51],[161,51],[161,95],[44,95],[44,51],[45,51]], ink)
  poly([[48,51],[54,51],[54,45],[75,45],[75,48],[79,48],[79,51],[157,51],[157,92],[48,92]], '#e9a52a')
  // A second sheet peeks out from the right of the resume.
  poly([[98,32],[151,32],[151,35],[155,35],[155,69],[98,69]], ink)
  rect(101,35,50,33,'#c4a4ed')
  rect(105,39,42,2,'#a17dce')
  poly([[65,12],[112,12],[112,15],[115,15],[115,18],[118,18],[118,21],[121,21],[121,24],[124,24],[124,27],[127,27],[127,75],[65,75]], ink)
  poly([[68,15],[110,15],[110,30],[124,30],[124,72],[68,72]], '#fffdf4')
  poly([[113,20],[115,20],[115,23],[119,23],[119,26],[121,26],[121,27],[113,27]], '#d3c8ab')
  rect(73,20,16,16,ink); rect(75,22,12,12,'#ccb2f5')
  rect(79,24,4,5,ink); rect(77,30,8,4,ink)
  rect(94,22,12,3,ink); rect(94,29,10,2,'#9c9486')
  rect(74,41,39,2,ink); rect(74,46,32,2,'#958f80')
  rect(74,51,42,2,'#b1a999')
  rect(74,56,26,2,'#b1a999')
  // Stepped top edge, highlight and folded side give the folder its depth.
  const face = [[40,58],[89,58],[89,56],[92,56],[92,53],[156,53],[156,56],[160,56],[160,60],[158,60],[158,70],[156,70],[156,80],[154,80],[154,90],[152,90],[152,99],[149,99],[149,102],[48,102],[48,99],[45,99],[45,91],[44,91],[44,80],[42,80],[42,69],[40,69]]
  c.save(); c.translate(4,3); poly(face,ink); c.restore(); poly(face,ink)
  poly([[43,61],[91,61],[91,59],[94,59],[94,56],[155,56],[155,59],[157,59],[157,66],[155,66],[155,77],[153,77],[153,87],[151,87],[151,96],[148,96],[148,99],[50,99],[50,96],[48,96],[48,88],[47,88],[47,78],[45,78],[45,68],[43,68]], '#ffcf45')
  rect(47,63,39,2,'#ffe998');rect(95,58,58,2,'#fff09b')
  rect(54,95,92,2,'#edaa27')
  for (let j = 0; j < 3; j++) for (let i = 0; i < 7; i++) if ((i+j)%2===0) rect(130+i*2,87+j*2,1,1,'#cf962e')
  rect(82,71,5,8,ink);rect(106,71,5,8,ink)
  rect(78,81,7,3,'#ff9663');rect(110,81,7,3,'#ff9663')
  rect(89,82,3,3,ink);rect(92,85,10,3,ink);rect(102,82,3,3,ink)
  // Floating voice bubble with a small waveform.
  poly([[145,15],[148,15],[148,12],[174,12],[174,15],[178,15],[178,32],[175,32],[175,35],[158,35],[158,38],[154,38],[154,41],[149,41],[149,35],[145,35],[145,32],[142,32],[142,18],[145,18]], ink)
  poly([[145,19],[148,19],[148,16],[150,16],[150,15],[172,15],[172,18],[175,18],[175,30],[172,30],[172,32],[155,32],[155,35],[152,35],[152,32],[148,32],[148,30],[145,30]], '#bba3fc')
  ;[4,8,12,6,9].forEach((h,i)=>rect(150+i*4,24-Math.floor(h/2),2,h,ink))
  sprite(c,'improve',29,29,1)
  sprite(c,'roast',151,78,2)
  rect(181,51,2,8,ink); rect(178,54,8,2,ink)
  rect(53,10,2,6,ink); rect(51,12,6,2,ink)
  rect(33,84,3,3,'#a382e3'); rect(130,9,3,3,'#ff9a71')
  rect(18,56,2,2,'#aaa38d'); rect(192,72,2,2,'#aaa38d')
}

export function PixelArt({ type, className = '' }: { type: Art; className?: string }) {
  const ref = useRef<HTMLCanvasElement>(null)
  const width = type === 'folder' ? 211 : Math.max(...sprites[type].map(row => row.length))
  const height = type === 'folder' ? 116 : sprites[type].length
  useLayoutEffect(() => {
    const c = ref.current?.getContext('2d')
    if (!c) return
    c.clearRect(0, 0, width, height)
    if (type === 'folder') folder(c)
    else sprite(c, type)
  }, [type, width, height])
  return <canvas ref={ref} width={width} height={height} className={'pixel-art ' + className} aria-hidden="true" />
}

