import * as THREE from 'three'
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js'
import { RoundedBoxGeometry } from 'three/examples/jsm/geometries/RoundedBoxGeometry.js'
import type { Place } from './api'

export type Role = 'source' | 'now' | 'past'
export type SceneItem = { key: string; model: Place | 'user'; name: string; number: number | null; parent: string | null; colour: string; role: Role; label: HTMLElement }

type Tick = (seconds: number) => void
type Model = { group: THREE.Group; tick: Tick }
type Node = Model & { item: SceneItem; to: THREE.Vector3; size: number; toSize: number; halo: THREE.Mesh; bump: number; wire: Wire | null; trunk: number; toTrunk: number; exit: number; entry: number }

const [WHITE, NAVY, SCREEN, PALE] = ['#f4f5ff', '#1e2a4a', '#101d4d', '#c9d6ff']
/** Width, height and depth of the block that every model stands on. */
const BLOCK = [2.5, 0.8, 1.9] as const
const TALL = 2.85 // a block with its model
const TURN = -0.36
const UP = Math.PI / 2

// ---- small helpers to put the models together

const paint = (color: THREE.ColorRepresentation, more: THREE.MeshPhysicalMaterialParameters = {}) =>
  new THREE.MeshPhysicalMaterial({ color, roughness: 0.42, clearcoat: 0.5, clearcoatRoughness: 0.35, ...more })
const light = (color: THREE.ColorRepresentation) => new THREE.MeshBasicMaterial({ color, toneMapped: false })
const tint = (colour: string, by: number) => new THREE.Color(colour).lerp(new THREE.Color(by > 0 ? '#ffffff' : '#0b1030'), Math.abs(by))
/** The same hue as a lamp. */
function lamp(colour: string) {
  const hsl = new THREE.Color(colour).getHSL({ h: 0, s: 0, l: 0 })
  return light(new THREE.Color().setHSL(hsl.h, 0.95, 0.62))
}

function put(to: THREE.Object3D, geometry: THREE.BufferGeometry, material: THREE.Material, x = 0, y = 0, z = 0) {
  const mesh = new THREE.Mesh(geometry, material)
  mesh.position.set(x, y, z)
  mesh.castShadow = mesh.receiveShadow = !(material instanceof THREE.MeshBasicMaterial)
  to.add(mesh)
  return mesh
}
const box = (w: number, h: number, d: number, r = 0.08) => new RoundedBoxGeometry(w, h, d, 4, Math.min(r, w / 2.01, h / 2.01, d / 2.01))
/** A disc with soft edges. */
function disc(radius: number, height: number, soft = 0.08) {
  const points = [new THREE.Vector2(0, 0)]
  for (let i = 0; i <= 6; i++) points.push(new THREE.Vector2(radius - soft + Math.sin((i / 6) * (Math.PI / 2)) * soft, soft - Math.cos((i / 6) * (Math.PI / 2)) * soft))
  for (let i = 0; i <= 6; i++) points.push(new THREE.Vector2(radius - soft + Math.cos((i / 6) * (Math.PI / 2)) * soft, height - soft + Math.sin((i / 6) * (Math.PI / 2)) * soft))
  points.push(new THREE.Vector2(0, height))
  return new THREE.LatheGeometry(points, 48)
}
function picture(w: number, h: number, draw: (c: CanvasRenderingContext2D) => void) {
  const canvas = document.createElement('canvas')
  canvas.width = w
  canvas.height = h
  draw(canvas.getContext('2d')!)
  const map = new THREE.CanvasTexture(canvas)
  map.colorSpace = THREE.SRGBColorSpace
  map.anisotropy = 8
  return new THREE.MeshBasicMaterial({ map, transparent: true, toneMapped: false, depthWrite: false })
}
const wave = (t: number, shift = 0) => (Math.sin(t + shift) + 1) / 2

// ---- the models. Each one shows its own kind of work while it is on stage

const MODELS: Record<SceneItem['model'], (g: THREE.Group, colour: string) => Tick> = {
  user(g, colour) {
    const [skin, hair, cloth] = [paint('#f6b48f', { clearcoat: 0.1 }), paint('#232b47'), paint(colour)]
    put(g, new THREE.CapsuleGeometry(0.5, 0.32, 8, 32), cloth, 0, 0.42).scale.set(1.18, 0.9, 0.85)
    const hood = put(g, new THREE.TorusGeometry(0.33, 0.13, 16, 40), cloth, 0, 0.9)
    hood.rotation.x = Math.PI / 2
    const head = new THREE.Group()
    head.position.y = 1.3
    g.add(head)
    put(head, new THREE.SphereGeometry(0.4, 40, 32), skin).scale.set(0.95, 1.05, 0.95)
    for (const x of [-0.38, 0.38]) put(head, new THREE.SphereGeometry(0.09, 16, 16), skin, x, -0.03, 0)
    const cap = put(head, new THREE.SphereGeometry(0.44, 40, 24, 0, Math.PI * 2, 0, Math.PI * 0.52), hair, 0, 0.07, -0.05)
    cap.rotation.x = -0.32
    put(head, new THREE.SphereGeometry(0.19, 24, 20), hair, 0.16, 0.38, 0.22).scale.set(1.5, 0.75, 1)
    for (const x of [-0.14, 0.14]) put(head, new THREE.SphereGeometry(0.042, 12, 12), hair, x, 0, 0.37)
    return (t) => {
      head.rotation.set(Math.sin(t * 1.3) * 0.05, 0.3 + Math.sin(t * 0.8) * 0.16, 0)
      head.position.y = 1.3 + Math.sin(t * 2) * 0.015
    }
  },
  page(g, colour) {
    const metal = paint('#b9c2da', { metalness: 0.55, roughness: 0.32 })
    put(g, box(2.05, 0.1, 1.2, 0.05), metal, 0, 0.06, 0.22)
    const keys = paint('#38436a')
    for (let row = 0; row < 3; row++) for (let i = 0; i < 11; i++) put(g, box(0.13, 0.03, 0.12, 0.015), keys, -0.8 + i * 0.16, 0.12, -0.1 + row * 0.16)
    put(g, box(0.6, 0.015, 0.28, 0.01), paint('#a3aeca'), 0, 0.115, 0.55)
    const lid = new THREE.Group()
    lid.position.set(0, 0.1, -0.36)
    lid.rotation.x = -0.2
    g.add(lid)
    put(lid, box(2.05, 1.4, 0.09, 0.07), metal, 0, 0.7)
    put(lid, box(1.93, 1.28, 0.03, 0.05), light(SCREEN), 0, 0.7, 0.04)
    const z = 0.062
    ;['#ff6b5e', '#ffc145', '#3ecf7a'].forEach((c, i) => put(lid, new THREE.CircleGeometry(0.03, 20), light(c), -0.86 + i * 0.09, 1.25, z))
    for (let i = 0; i < 4; i++) {
      put(lid, new THREE.CircleGeometry(0.036, 20), light(tint(colour, 0.35)), -0.84, 1.02 - i * 0.17, z)
      put(lid, box(0.2, 0.04, 0.01, 0.02), light(tint(colour, 0.15)), -0.67, 1.02 - i * 0.17, z)
    }
    put(lid, box(1.36, 1.02, 0.012, 0.05), light('#f7f8ff'), 0.23, 0.63, z)
    // Messages come up one after the other, and the last one is typed.
    const rows = [[0.72, true], [0.8, false], [0.62, true], [0.92, false]].map(([w, own], i) => {
      const row = new THREE.Group()
      row.position.set(0.23 + (own ? 0.6 : -0.6), 1 - i * 0.21, z + 0.012)
      put(row, box(w as number, 0.14, 0.012, 0.05), light(own ? colour : PALE), ((own ? -1 : 1) * (w as number)) / 2)
      lid.add(row)
      return row
    })
    put(lid, box(1.2, 0.12, 0.012, 0.05), light('#dfe5fb'), 0.23, 0.2, z + 0.012)
    const caret = put(lid, box(0.02, 0.08, 0.012, 0.005), light(colour), -0.3, 0.2, z + 0.02)
    return (t) => {
      const at = (t * 1.1) % 6
      rows.forEach((row, i) => row.scale.setScalar(Math.max(0.001, THREE.MathUtils.smoothstep(at, i, i + 0.45))))
      caret.visible = t % 1 < 0.55
    }
  },
  server(g, colour) {
    const shell = paint(NAVY, { roughness: 0.35 })
    const blink: [THREE.Mesh, number][] = []
    const slabs = [0, 1, 2].map((i) => {
      const slab = new THREE.Group()
      slab.position.y = 0.28 + i * 0.57
      g.add(slab)
      put(slab, box(1.65, 0.5, 1.35, 0.14), shell)
      const bar = put(slab, box(0.5, 0.08, 0.02, 0.04), lamp(colour), -0.3, 0, 0.68)
      put(slab, new THREE.CircleGeometry(0.05, 20), lamp(colour), -0.66, 0, 0.685)
      blink.push([bar, i])
      for (let k = 0; k < 3; k++) blink.push([put(slab, new THREE.CircleGeometry(0.038, 20), light(['#ffb14a', '#4adf98', '#7f8db8'][k]), 0.3 + k * 0.15, 0, 0.685), i * 2 + k])
      for (let k = 0; k < 3; k++) {
        const vent = put(slab, box(0.02, 0.09, k === 2 ? 0.36 : 0.09, 0.01), light('#ff9d42'), 0.83, 0, 0.42 - k * 0.16 - (k === 2 ? 0.12 : 0))
        blink.push([vent, i + k * 1.7])
      }
      return slab
    })
    const mark = put(g, new THREE.PlaneGeometry(1, 0.7), picture(320, 224, (c) => {
      c.strokeStyle = `#${lamp(colour).color.getHexString()}`
      c.lineWidth = 24
      c.lineCap = c.lineJoin = 'round'
      c.stroke(new Path2D('M95 60 L40 112 L95 164 M225 60 L280 112 L225 164 M182 40 L138 184'))
    }), 0, 1.7)
    mark.rotation.x = -Math.PI / 2
    return (t) => {
      blink.forEach(([mesh, shift], i) => {
        if (i % 7 === 0) mesh.scale.x = 0.35 + 0.65 * wave(t * 3.2, shift * 1.9)
        else mesh.visible = Math.sin(t * 7 + shift * 2.3) > -0.55
      })
      slabs.forEach((slab, i) => { slab.position.y = 0.28 + i * 0.57 + wave(t * 2.2, -i) * 0.035 * i })
      mark.position.y = 1.7 + wave(t * 2.2, -2) * 0.07
    }
  },
  database(g, colour) {
    const [side, top] = [paint(colour, { roughness: 0.3 }), paint(tint(colour, 0.06), { roughness: 0.3 })]
    const parts = [0, 1, 2].map((i) => put(g, disc(0.78, 0.5, 0.1), i === 2 ? top : side, 0, i * 0.54))
    const lamps = [0, 1, 2].map((i) => {
      const dot = put(g, new THREE.SphereGeometry(0.05, 16, 16), light('#ffffff'), 0.3, i * 0.54 + 0.25, 0.72)
      put(g, box(0.3, 0.05, 0.03, 0.02), light(tint(colour, 0.6)), -0.02, i * 0.54 + 0.25, 0.775)
      return dot
    })
    // A new row comes down and is stored.
    const row = put(g, box(0.72, 0.13, 0.42, 0.05), paint('#ffffff'))
    const cell = put(row, box(0.4, 0.02, 0.1, 0.01), light(colour), 0.05, 0.065, 0)
    cell.castShadow = false
    return (t) => {
      const at = (t % 2.2) / 2.2
      row.position.y = 2.25 - THREE.MathUtils.smoothstep(at, 0.15, 0.6) * 0.72
      row.scale.setScalar(Math.max(0.001, THREE.MathUtils.smoothstep(at, 0, 0.18) * (1 - THREE.MathUtils.smoothstep(at, 0.52, 0.64))))
      parts.forEach((part, i) => {
        const hit = Math.max(0, 1 - Math.abs(at - 0.64 - (2 - i) * 0.08) * 12)
        part.scale.set(1 + hit * 0.05, 1, 1 + hit * 0.05)
        lamps[i].visible = hit > 0.1 || Math.sin(t * 5 + i * 2) > 0.2
      })
    }
  },
  ai(g, colour) {
    const chip = new THREE.Group()
    chip.position.set(0, 0.92, 0)
    chip.rotation.x = -0.16
    g.add(chip)
    put(g, box(1.1, 0.16, 0.7, 0.07), paint(NAVY), 0, 0.08)
    const gold = paint('#ffc15c', { metalness: 0.5, roughness: 0.3 })
    for (let i = 0; i < 5; i++) for (const s of [-1, 1]) {
      put(chip, box(0.24, 0.09, 0.09, 0.03), gold, s * 0.78, -0.48 + i * 0.24)
      put(chip, box(0.09, 0.24, 0.09, 0.03), gold, -0.48 + i * 0.24, s * 0.78)
    }
    put(chip, box(1.46, 1.46, 0.3, 0.14), paint(NAVY))
    const core = put(chip, box(0.98, 0.98, 0.16, 0.12), paint(colour, { roughness: 0.25, emissive: colour, emissiveIntensity: 0.4 }), 0, 0, 0.14)
    put(chip, new THREE.PlaneGeometry(0.86, 0.86), picture(256, 256, (c) => {
      c.fillStyle = '#fff'
      c.font = '700 122px "Geist Variable", sans-serif'
      c.textAlign = 'center'
      c.textBaseline = 'middle'
      c.fillText('AI', 128, 136)
    }), 0, 0, 0.226)
    const sparks = Array.from({ length: 6 }, () => put(chip, new THREE.SphereGeometry(0.05, 16, 16), light(tint(colour, 0.45))))
    return (t) => {
      ;(core.material as THREE.MeshPhysicalMaterial).emissiveIntensity = 0.25 + wave(t * 3.4) * 0.75
      sparks.forEach((spark, i) => {
        const a = t * 1.5 + (i / 6) * Math.PI * 2
        spark.position.set(Math.cos(a) * 1.02, Math.sin(a) * 1.02, 0.12)
        spark.scale.setScalar(0.5 + wave(t * 4, i))
      })
      chip.position.y = 0.96 + Math.sin(t * 1.7) * 0.035
    }
  },
  queue(g, colour) {
    // A board of jobs that get done one after the other, and the gear that works on them.
    const shell = paint(NAVY, { roughness: 0.35 })
    const board = new THREE.Group()
    board.position.set(-0.12, 0.92, -0.12)
    board.rotation.x = -0.12
    g.add(board)
    put(g, box(1.3, 0.16, 0.8, 0.07), shell, -0.12, 0.08, -0.1)
    put(board, box(1.8, 1.56, 0.32, 0.16), shell)
    const jobs = [0, 1, 2].map((i) => {
      const row = new THREE.Group()
      row.position.set(0, 0.45 - i * 0.44, 0.17)
      board.add(row)
      put(row, box(1.52, 0.35, 0.08, 0.1), paint('#f4f6ff'))
      const done = put(row, new THREE.CircleGeometry(0.1, 28), light(colour), -0.56, 0, 0.046)
      put(row, new THREE.RingGeometry(0.085, 0.11, 28), light(tint(colour, 0.35)), -0.56, 0, 0.045)
      put(row, box(0.92, 0.09, 0.01, 0.04), light(PALE), 0.16, 0, 0.045)
      const bar = put(row, box(0.92, 0.09, 0.014, 0.04).translate(0.46, 0, 0), light(colour), -0.3, 0, 0.05)
      return { row, bar, done }
    })
    const gear = new THREE.Group()
    gear.position.set(0.82, 0.5, 0.5)
    g.add(gear)
    const steel = paint(colour, { roughness: 0.28 })
    put(gear, disc(0.36, 0.24, 0.06), steel, 0, 0, -0.12).rotation.x = UP
    for (let i = 0; i < 8; i++) {
      const tooth = put(gear, box(0.2, 0.2, 0.22, 0.05), steel, Math.cos((i / 8) * UP * 4) * 0.4, Math.sin((i / 8) * UP * 4) * 0.4, 0)
      tooth.rotation.z = (i / 8) * UP * 4
    }
    put(gear, disc(0.15, 0.04, 0.02), paint('#ffffff'), 0, 0, 0.11).rotation.x = UP
    return (t) => {
      const at = (t * 0.7) % 4
      jobs.forEach(({ row, bar, done }, i) => {
        const part = THREE.MathUtils.clamp(at - i, 0, 1)
        bar.scale.x = Math.max(0.001, THREE.MathUtils.smoothstep(part, 0, 0.9))
        done.scale.setScalar(Math.max(0.001, THREE.MathUtils.smoothstep(part, 0.85, 1)))
        row.position.z = 0.17 + Math.sin(part * Math.PI) * 0.07
      })
      gear.rotation.z = -t * 1.3
    }
  },
  mail(g, colour) {
    const letter = new THREE.Group()
    letter.position.y = 0.85
    letter.rotation.x = -0.14
    g.add(letter)
    put(letter, box(1.9, 1.25, 0.26, 0.12), paint(colour))
    const page = put(letter, box(1.5, 1, 0.05, 0.04), paint('#ffffff'), 0, 0.2, 0.17)
    for (let i = 0; i < 3; i++) put(page, box(1.1 - i * 0.25, 0.07, 0.01, 0.03), light(PALE), -i * 0.12, 0.33 - i * 0.16, 0.03)
    const front = new THREE.Shape([new THREE.Vector2(-0.93, 0.5), new THREE.Vector2(0, -0.12), new THREE.Vector2(0.93, 0.5), new THREE.Vector2(0.93, -0.58), new THREE.Vector2(-0.93, -0.58)])
    put(letter, new THREE.ExtrudeGeometry(front, { depth: 0.05, bevelSize: 0.02, bevelThickness: 0.02 }), paint(tint(colour, 0.22)), 0, 0, 0.21)
    return (t) => {
      page.position.y = 0.12 + wave(t * 2) * 0.32
      letter.position.y = 0.87 + Math.sin(t * 2) * 0.03
    }
  },
  file(g, colour) {
    put(g, box(1.8, 1.2, 0.16, 0.08), paint(tint(colour, -0.2)), 0, 0.68, -0.28)
    put(g, box(0.75, 0.3, 0.16, 0.08), paint(tint(colour, -0.2)), -0.5, 1.28, -0.28)
    const pages = [0, 1, 2].map((i) => {
      const page = put(g, box(1.35, 1.2, 0.05, 0.05), paint('#ffffff'), -0.1 + i * 0.1, 0.8, -0.1 + i * 0.12)
      for (let k = 0; k < 4; k++) put(page, box(k % 2 ? 0.7 : 1, 0.06, 0.01, 0.03), light(PALE), k % 2 ? -0.15 : 0, 0.42 - k * 0.15, 0.03)
      return page
    })
    const front = put(g, box(1.9, 1, 0.16, 0.1), paint(colour), 0, 0.52, 0.36)
    front.rotation.x = 0.16
    return (t) => pages.forEach((page, i) => { page.position.y = 0.86 + Math.max(0, Math.sin(t * 1.8 - i * 1.2)) * 0.3 })
  },
  cloud(g, colour) {
    const cloud = paint('#ffffff', { roughness: 0.55 })
    const puffs = [[-0.72, 0.62, 0.42], [-0.28, 1.05, 0.55], [0.4, 1, 0.5], [0.8, 0.6, 0.4], [0, 0.6, 0.5]].map(([x, y, r]) => {
      const puff = put(g, new THREE.SphereGeometry(r, 40, 32), cloud, x, y, -0.22)
      puff.scale.z = 0.7
      return puff
    })
    const lamps: THREE.Mesh[] = []
    ;[-0.5, 0, 0.5].forEach((x, i) => {
      const tall = i === 1 ? 1.1 : 0.85
      put(g, box(0.42, tall, 0.4, 0.05), paint(NAVY), x, tall / 2 + 0.05, 0.36)
      for (let y = 0.2; y < tall; y += 0.2) lamps.push(put(g, box(0.24, 0.05, 0.01, 0.02), lamp(colour), x, y + 0.02, 0.565))
    })
    return (t) => {
      puffs.forEach((puff, i) => { puff.position.y += Math.cos(t * 1.4 + i) * 0.0006 })
      lamps.forEach((lamp, i) => { lamp.scale.x = 0.3 + 0.7 * wave(t * 4, i * 1.7) })
    }
  },
}

function block(item: SceneItem): Model & { halo: THREE.Mesh } {
  const group = new THREE.Group()
  const halo = put(group, box(BLOCK[0] + 0.16, 0.2, BLOCK[2] + 0.16, 0.1), light(item.colour), 0, 0.07)
  put(group, box(...BLOCK, 0.24), paint(WHITE, { roughness: 0.5 }), 0, BLOCK[1] / 2)
  put(group, new THREE.PlaneGeometry(2.3, 0.62), picture(920, 248, (c) => {
    c.font = '600 128px "Geist Variable", sans-serif'
    c.textBaseline = 'middle'
    const badge = item.number === null ? 0 : 172
    const wide = Math.min(c.measureText(item.name).width, 880 - badge)
    let x = (920 - wide - badge) / 2
    if (badge) {
      c.fillStyle = item.colour
      c.beginPath()
      c.arc(x + 68, 124, 68, 0, 7)
      c.fill()
      c.fillStyle = '#fff'
      c.textAlign = 'center'
      c.font = '600 92px "Geist Variable", sans-serif'
      c.fillText(String(item.number), x + 68, 130)
      x += badge
    }
    c.font = '600 128px "Geist Variable", sans-serif'
    c.textAlign = 'left'
    c.fillStyle = '#16204a'
    c.fillText(item.name, x, 130, wide)
  }), 0, BLOCK[1] / 2, BLOCK[2] / 2 + 0.006)
  const shade = put(group, new THREE.PlaneGeometry(4.6, 3.6), picture(256, 256, (c) => {
    const fade = c.createRadialGradient(128, 128, 20, 128, 128, 128)
    fade.addColorStop(0, 'rgba(52, 66, 140, 0.5)')
    fade.addColorStop(0.5, 'rgba(52, 66, 140, 0.2)')
    fade.addColorStop(1, 'rgba(52, 66, 140, 0)')
    c.fillStyle = fade
    c.fillRect(0, 0, 256, 256)
  }), 0, -0.04, 0.1)
  shade.rotation.x = -Math.PI / 2
  shade.renderOrder = -1
  const model = new THREE.Group()
  model.position.y = BLOCK[1]
  model.scale.setScalar(0.98)
  group.add(model)
  group.rotation.y = TURN
  return { group, halo, tick: MODELS[item.model](model, item.colour) }
}

const CALM = new THREE.Color('#a4b1ea')
/** Soft pulses that run along a connection. */
const pulses = () => {
  const { map } = picture(256, 4, (c) => {
    const fade = c.createLinearGradient(0, 0, 256, 0)
    fade.addColorStop(0, '#000')
    fade.addColorStop(0.35, '#000')
    fade.addColorStop(0.85, '#fff')
    fade.addColorStop(1, '#000')
    c.fillStyle = fade
    c.fillRect(0, 0, 256, 4)
  })
  map!.wrapS = THREE.RepeatWrapping
  return map!
}
/** A solid arrow head with soft corners. Its base is at 0, and it is made for a line with radius 1. */
function arrowHead() {
  const [long, half, soft] = [5, 3.1, 0.8]
  const tips = [new THREE.Vector2(0, -half), new THREE.Vector2(long, 0), new THREE.Vector2(0, half)]
  const shape = new THREE.Shape()
  tips.forEach((tip, i) => {
    const [before, after] = [tips[(i + 2) % 3], tips[(i + 1) % 3]].map((other) => tip.clone().add(other.clone().sub(tip).setLength(soft)))
    if (i === 0) shape.moveTo(before.x, before.y)
    else shape.lineTo(before.x, before.y)
    shape.quadraticCurveTo(tip.x, tip.y, after.x, after.y)
  })
  shape.closePath()
  return new THREE.ExtrudeGeometry(shape, { depth: 0.7, bevelSize: 0.5, bevelThickness: 0.6, bevelSegments: 5, curveSegments: 10 }).translate(0, 0, -0.35)
}

/** A connection with rounded corners. It has the colour of its step while on stage, and is a thin quiet line later. */
class Wire {
  group = new THREE.Group()
  drawn = 0
  private thick: number
  private rest: number // how thick it is while nothing happens on it
  private calm: THREE.Color
  private own: THREE.Color
  private skin: THREE.MeshPhysicalMaterial
  private flow = pulses()
  private tube: THREE.Mesh
  private plug: THREE.Mesh
  private head: THREE.Mesh
  private parcel = new THREE.Group()
  private curve = new THREE.CurvePath<THREE.Vector3>()
  private shape = ''

  constructor(colour: string, whole: boolean) {
    this.own = new THREE.Color(colour)
    this.calm = whole ? this.own.clone().lerp(new THREE.Color('#ffffff'), 0.3) : CALM
    this.thick = this.rest = whole ? 0.055 : 0.034
    this.skin = paint(this.calm, { roughness: 0.3, emissive: '#ffffff', emissiveMap: this.flow, emissiveIntensity: 0.5 })
    this.tube = put(this.group, new THREE.BufferGeometry(), this.skin)
    this.plug = put(this.group, new THREE.SphereGeometry(1.9, 24, 18), paint(colour, { roughness: 0.3 }))
    this.head = put(this.group, arrowHead(), this.plug.material as THREE.Material)
    put(this.parcel, box(0.56, 0.4, 0.12, 0.08), paint('#ffffff'))
    put(this.parcel, box(0.34, 0.08, 0.02, 0.03), light(colour), 0, 0.07, 0.065)
    put(this.parcel, box(0.22, 0.05, 0.02, 0.02), light(PALE), -0.06, -0.07, 0.065)
    this.group.add(this.parcel)
  }

  private bend(from: THREE.Vector3, to: THREE.Vector3, trunk: number) {
    const side = Math.sign(to.x - trunk) || 1
    const end = to.clone().setX(to.x - side * 5 * this.thick)
    const points = [from, new THREE.Vector3(trunk, from.y, 0), new THREE.Vector3(trunk, to.y, 0), end]
    const shape = [...points.flatMap((p) => [p.x, p.y]), this.thick].map((n) => n.toFixed(3)).join()
    if (shape === this.shape) return
    this.shape = shape
    this.curve = new THREE.CurvePath()
    let at = points[0]
    const line = (next: THREE.Vector3) => {
      if (at.distanceTo(next) > 0.004) this.curve.add(new THREE.LineCurve3(at, next))
      at = next
    }
    for (const i of [1, 2]) {
      const [before, corner, after] = [points[i - 1], points[i], points[i + 1]]
      const soft = Math.min(0.3, before.distanceTo(corner) / 2, corner.distanceTo(after) / 2)
      if (soft < 0.01) continue
      line(corner.clone().lerp(before, soft / corner.distanceTo(before)))
      const out = corner.clone().lerp(after, soft / corner.distanceTo(after))
      this.curve.add(new THREE.QuadraticBezierCurve3(at, corner, out))
      at = out
    }
    line(end)
    this.tube.geometry.dispose()
    this.tube.geometry = new THREE.TubeGeometry(this.curve, 140, this.thick, 12)
  }

  /** Returns how strongly the data arrives right now. */
  tick(from: THREE.Vector3, to: THREE.Vector3, trunk: number, t: number, ease: number, on: boolean, still: boolean) {
    this.group.visible = this.drawn > 0.01
    if (!this.group.visible) return 0
    this.thick += ((on ? 0.085 : this.rest) - this.thick) * ease
    this.skin.color.lerp(on ? this.own : this.calm, ease)
    this.bend(from, to, trunk)
    const { thick } = this
    const long = this.curve.getLength()
    const reach = THREE.MathUtils.smoothstep(this.drawn, 0, 1)
    this.tube.geometry.setDrawRange(0, Math.floor(reach * 140) * 12 * 6)
    this.flow.repeat.x = Math.max(1, long / 1.7)
    this.flow.offset.x = still ? 0 : -(t * (on ? 0.85 : 0.3)) % 1
    this.plug.position.copy(from)
    this.plug.scale.setScalar(thick)
    const along = this.curve.getTangentAt(Math.max(0.001, reach))
    this.curve.getPointAt(reach, this.head.position)
    this.head.rotation.z = Math.atan2(along.y, along.x)
    this.head.scale.setScalar(thick)
    this.parcel.visible = on && this.drawn === 1
    if (!this.parcel.visible) return 0
    const at = still ? 0.5 : (t % 2.2) / 2.2
    const go = THREE.MathUtils.smootherstep(at, 0.05, 0.82)
    this.curve.getPointAt(go, this.parcel.position)
    this.parcel.position.z = 0.42
    this.parcel.rotation.set(0, -0.25, Math.sin(go * Math.PI * 2) * -0.1)
    this.parcel.scale.setScalar(Math.max(0.001, Math.min(1, go * 7, (1 - go) * 7)))
    return Math.max(0, 1 - Math.abs(at - 0.84) * 9)
  }
}

const UNIT = 60 // pixels for one unit of the scene
const TILT = 0.27

/** Draws the flow as a graph of models, and keeps the labels of the page under them. */
export class FlowScene {
  private renderer: THREE.WebGLRenderer
  private scene = new THREE.Scene()
  private camera = new THREE.PerspectiveCamera(6, 1, 1, 600)
  private nodes = new Map<string, Node>()
  private leaving: Node[] = []
  private pair = ''
  private frame = 0
  private last = 0
  private time = 0
  private watch: ResizeObserver
  private still: boolean
  private canvas: HTMLCanvasElement
  private whole: boolean

  /** `whole`: all models are equals that stay, instead of steps that come one by one. */
  constructor(canvas: HTMLCanvasElement, still: boolean, whole = false) {
    this.canvas = canvas
    this.whole = whole
    this.still = still
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true })
    this.renderer.toneMapping = THREE.NeutralToneMapping
    this.renderer.shadowMap.enabled = true
    this.renderer.shadowMap.type = THREE.PCFShadowMap
    const room = new THREE.PMREMGenerator(this.renderer)
    this.scene.environment = room.fromScene(new RoomEnvironment(), 0.04).texture
    this.scene.environmentIntensity = 0.62
    room.dispose()
    const sun = new THREE.DirectionalLight('#ffffff', 2.1)
    sun.position.set(-7, 15, 13)
    sun.castShadow = true
    sun.shadow.mapSize.set(2048, 2048)
    Object.assign(sun.shadow.camera, { left: -14, right: 14, top: 11, bottom: -11, near: 1, far: 46 })
    sun.shadow.radius = 4
    sun.shadow.normalBias = 0.03
    this.scene.add(sun, new THREE.HemisphereLight('#ffffff', '#c3ccff', 0.9))
    this.watch = new ResizeObserver(() => this.layout(true))
    this.watch.observe(canvas.parentElement!)
    if (!still) this.frame = requestAnimationFrame(this.run)
  }

  show(items: SceneItem[]) {
    const fresh = this.nodes.size === 0
    const keys = new Set(items.map((item) => item.key))
    for (const [key, node] of this.nodes) if (!keys.has(key)) {
      node.toSize = 0
      this.leaving.push(node)
      if (node.wire) this.drop(node.wire.group)
      this.nodes.delete(key)
    }
    for (const item of items) {
      const known = this.nodes.get(item.key)
      if (known) known.item = item
      else {
        const made = block(item)
        const wire = item.parent === null ? null : new Wire(item.colour, this.whole)
        this.scene.add(made.group)
        if (wire) this.scene.add(wire.group)
        this.nodes.set(item.key, { ...made, item, wire, to: new THREE.Vector3(), size: 0, toSize: 1, bump: 0, trunk: 0, toTrunk: 0, exit: 1, entry: -1 })
      }
    }
    const pair = items.find((item) => item.role === 'now')?.key ?? ''
    if (pair !== this.pair) this.time = 0
    this.pair = pair
    this.layout(fresh)
  }

  /**
   * One column for each call that leads further, and one lane for each branch. A path that is too long for the
   * width goes down at the edge and comes back. The two steps on stage get the most room.
   */
  private layout(jump = false) {
    const { clientWidth: w, clientHeight: h } = this.canvas.parentElement!
    if (!w || !h || !this.nodes.size) return
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
    this.renderer.setSize(w, h, false)
    this.camera.aspect = w / h
    const far = h / UNIT / 2 / Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2))
    this.camera.position.set(0, Math.sin(TILT) * far, Math.cos(TILT) * far)
    this.camera.lookAt(0, 0, 0)
    this.camera.updateProjectionMatrix()

    const nodes = [...this.nodes.values()] // in the order of the steps, so a parent comes before its children
    const depth = new Map<Node, number>()
    const parent = (node: Node) => (node.item.parent === null ? undefined : this.nodes.get(node.item.parent))
    for (const node of nodes) depth.set(node, parent(node) ? depth.get(parent(node)!)! + 1 : 0)
    const deep = Math.max(...depth.values()) + 1
    const folds = Math.ceil(deep / (w < 500 ? 3 : w < 900 ? 4 : 5))
    const columns = Math.ceil(deep / folds)
    const fold = (node: Node) => Math.floor(depth.get(node)! / columns)
    const onStage = (node: Node) => this.whole || node.item.role !== 'past'

    const span = new Map<Node, [number, number]>()
    let lanes = 0
    const lay = (node: Node) => {
      const inner = nodes.filter((n) => parent(n) === node && fold(n) === fold(node))
      const first = lanes
      if (inner.length) inner.forEach(lay)
      else lanes++
      span.set(node, [first, lanes - 1])
    }
    for (let f = 0; f < folds; f++) nodes.filter((n) => fold(n) === f && (!parent(n) || fold(parent(n)!) !== f)).forEach(lay)

    const [padX, padY, under, tag] = [18, 14, this.whole ? 54 : w < 500 ? 96 : 78, 22]
    const big = new Set(nodes.filter(onStage).map((n) => span.get(n)!).filter(([a, b]) => a === b).map(([a]) => a))
    const [H, few] = [h - 2 * padY, lanes - big.size]
    const tall = few ? Math.min(H * 0.8 / Math.max(1, big.size), Math.max(200, (H * 2.3) / (big.size * 2.3 + few))) : H / big.size
    const tops = [padY]
    for (let i = 0; i < lanes; i++) tops.push(tops[i] + (big.has(i) ? tall : (H - big.size * tall) / few))

    for (let f = 0; f < folds; f++) {
      const here = nodes.filter((n) => fold(n) === f)
      const back = f % 2 === 1
      const column = (node: Node) => (back ? columns - 1 - (depth.get(node)! % columns) : depth.get(node)! % columns)
      const main = new Set(here.filter(onStage).map(column))
      const weights = Array.from<unknown, number>({ length: columns }, (_, c) => (main.has(c) ? 2.1 : 1))
      const one = (w - 2 * padX) / weights.reduce((a, b) => a + b)
      const lefts = [padX]
      weights.forEach((weight, c) => lefts.push(lefts[c] + weight * one))
      for (const node of here) {
        const [c, [a, b]] = [column(node), span.get(node)!]
        const [wide, high] = [lefts[c + 1] - lefts[c], tops[b + 1] - tops[a]]
        const text = onStage(node) ? under : tag
        const size = Math.max(0.16, Math.min(this.whole ? 1.1 : 1.6, onStage(node) ? 1.6 : 0.62, (wide * 0.64) / (3 * UNIT), (high - text - 10) / ((TALL + 0.2) * UNIT)))
        const y = (tops[a] + tops[b + 1]) / 2 + (size * TALL * UNIT - text) / 2
        node.to.set(((lefts[c] + lefts[c + 1]) / 2 - w / 2) / UNIT, (h / 2 - y) / UNIT / Math.cos(TILT) + 0.36 * size, 0)
        node.toSize = size
        node.item.label.style.width = `${wide - (onStage(node) && !this.whole ? 46 : 6)}px`
        const from = parent(node)
        const turns = from && fold(from) !== f
        // From the side on which the parent lies, or at the edge when the path turns around.
        node.entry = back ? 1 : -1
        node.exit = turns ? node.entry : -node.entry
        const edge = node.entry === 1 ? lefts[c + 1] : lefts[c]
        node.toTrunk = ((turns ? (node.entry === 1 ? w - 9 : 9) : edge + node.entry * 14) - w / 2) / UNIT
        if (jump) {
          node.size = size
          node.trunk = node.toTrunk
        } else if (node.size === 0) {
          node.group.position.copy(from?.group.position ?? node.to) // it comes out of the step that leads to it
          node.trunk = node.toTrunk
        }
      }
    }
    // Steps in the same lanes are level with the largest of them, so that a straight path stays straight.
    for (const node of nodes) {
      const level = nodes.filter((n) => span.get(n)!.join() === span.get(node)!.join()).reduce((a, b) => (b.toSize > a.toSize ? b : a))
      if (level !== node) node.to.y = level.to.y + 1.2 * (level.toSize - node.toSize)
    }
    if (jump) for (const node of nodes) node.group.position.copy(node.to)
    if (this.still || jump) this.draw(0)
  }

  private run = (now: number) => {
    this.frame = requestAnimationFrame(this.run)
    const dt = Math.min(0.05, (now - this.last) / 1000)
    this.last = now
    this.time += dt
    this.draw(dt)
  }

  private draw(dt: number) {
    const { nodes, still, time } = this
    const ease = still ? 1 : 1 - Math.exp(-dt * 4.6)
    for (const node of [...nodes.values(), ...this.leaving]) {
      node.group.position.lerp(node.to, ease)
      node.size += (node.toSize - node.size) * ease
      node.trunk += (node.toTrunk - node.trunk) * ease
      const { role, label } = node.item
      node.bump *= Math.exp(-dt * 7)
      const hover = (role === 'past' || this.whole) && label.matches(':hover, :focus-visible') ? (this.whole ? 1.05 : 1.12) : 1
      node.group.scale.setScalar(Math.max(0.001, node.size * hover * (1 + node.bump * 0.035)))
      node.halo.visible = role === 'now'
      if (still || this.whole || role !== 'past') node.tick(still ? 2.6 : performance.now() / 1000)
    }
    this.leaving = this.leaving.filter((node) => {
      if (node.size > 0.02 && !still) return true
      this.drop(node.group)
      return false
    })

    const end = (node: Node, side: number) => node.group.position.clone().add(new THREE.Vector3(side * (1.5 * node.size + 0.07), 1.2 * node.size, 0))
    for (const node of nodes.values()) {
      const from = node.item.parent === null ? undefined : nodes.get(node.item.parent)
      if (!node.wire || !from) continue
      if (still) node.wire.drawn = 1
      else if (node.group.position.distanceTo(node.to) < 0.5) node.wire.drawn = Math.min(1, node.wire.drawn + dt * 1.7)
      const [a, b] = [end(from, node.exit), end(node, node.entry)]
      if (Math.abs(a.y - b.y) < 0.06) a.y = b.y
      const on = node.item.role === 'now'
      if (node.wire.tick(a, b, node.trunk, on ? time : performance.now() / 1000, ease, on, still) > 0.5) node.bump = 1
    }
    this.renderer.render(this.scene, this.camera)
    this.place([...nodes.values()])
  }

  private place(list: Node[]) {
    const { clientWidth: w, clientHeight: h } = this.canvas.parentElement!
    const at = new THREE.Vector3()
    for (const { group, size, item } of list) {
      at.copy(group.position).project(this.camera)
      const tall = TALL * size * UNIT
      const y = ((1 - at.y) / 2) * h + 0.36 * size * UNIT
      item.label.style.setProperty('--tall', `${tall.toFixed(1)}px`)
      item.label.style.transform = `translate(${(((at.x + 1) / 2) * w).toFixed(1)}px, ${(y - tall).toFixed(1)}px) translateX(-50%)`
    }
  }

  private drop(object: THREE.Object3D) {
    object.removeFromParent()
    object.traverse((part) => {
      if (!(part instanceof THREE.Mesh || part instanceof THREE.Line)) return
      part.geometry.dispose()
      const material = part.material as THREE.MeshBasicMaterial | THREE.MeshPhysicalMaterial
      material.map?.dispose()
      if (material instanceof THREE.MeshPhysicalMaterial) material.emissiveMap?.dispose()
      material.dispose()
    })
  }

  destroy() {
    cancelAnimationFrame(this.frame)
    this.watch.disconnect()
    this.scene.environment?.dispose()
    ;[...this.scene.children].forEach((child) => this.drop(child))
    this.renderer.dispose()
  }
}
