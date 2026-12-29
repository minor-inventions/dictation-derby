// One-time corpus preparation. The checked-in WAV files define v1.
const speech = require('./.tools/node_modules/mespeak')
const fs = require('fs')
speech.loadConfig(require('./.tools/node_modules/mespeak/src/mespeak_config.json'))
speech.loadVoice(require('./.tools/node_modules/mespeak/voices/en/en-us.json'))
const prompts = [
  ['plain', 'Please send the draft before lunch.', 'Please send the draft before lunch.'],
  ['name', 'Ask Maya Chen to call back.', 'Ask Maya Chen to call back.'],
  ['number', 'We need forty two boxes.', 'We need 42 boxes.'],
  ['command', 'First line new paragraph second line period', 'First line\n\nSecond line.'],
  ['correction', 'Meet me on Monday, sorry, Tuesday.', 'Meet me on Tuesday.'],
  ['punctuation', 'Are you ready question mark', 'Are you ready?']
]
const rows = prompts.map(([id, spoken, target]) => {
  const audio = Buffer.from(speech.speak(spoken, {rawdata:'buffer', speed:155}))
  audio.writeUInt32LE(audio.length - 8, 4)
  audio.writeUInt32LE(audio.length - 44, 40)
  fs.writeFileSync('clips/'+id+'.wav', audio)
  return {id, spoken, target, sha256:require('crypto').createHash('sha256').update(audio).digest('hex')}
})
fs.writeFileSync('v1.json', JSON.stringify(rows,null,2)+'\n')
