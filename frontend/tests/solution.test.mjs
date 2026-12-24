import assert from 'node:assert/strict'
import test from 'node:test'
import { distinctSolution } from '../src/components/solution.ts'

test('numbered answer repeats the same steps only once', () => {
  const steps = ['P = VI', 'P = 12 W']
  assert.deepEqual(distinctSolution('1. P = VI\n2. P = 12 W。', steps), { text: '', steps })
  assert.equal(distinctSolution('P = 12 W', steps).text, '')
})

test('keep a unique conclusion, units and a different method', () => {
  const steps = ['P = VI', 'P = 12']
  const extra = 'P = 12 W\n也可用 P = I²R。\n所以功率增大。'
  assert.equal(distinctSolution('P = VI\n' + extra, steps).text, extra)
})
