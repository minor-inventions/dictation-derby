// Corpus preparation only. The committed WAV bytes define detail-v1.
const speech = require('./.tools/node_modules/mespeak')
const fs = require('fs')
const crypto = require('crypto')
speech.loadConfig(require('./.tools/node_modules/mespeak/src/mespeak_config.json'))
const voices = ['en-us', 'en-rp']
for (const voice of voices) {
  speech.loadVoice(require('./.tools/node_modules/mespeak/voices/en/' + voice + '.json'))
}
const pairs = [
  ['name', 'invite', 'Invite', 'to lunch.', ['Nina Patel', 'Mina Patel']],
  ['name', 'email', 'Email', 'the notes.', ['Jordan Blake', 'Jordan Black']],
  ['name', 'book', 'Book', 'for Friday.', ['Lena Park', 'Lena Clark']],
  ['quantity', 'chairs', 'Reserve', 'chairs.', ['fifteen', 'fifty'], ['15', '50']],
  ['quantity', 'days', 'Allow', 'days.', ['thirteen', 'thirty'], ['13', '30']],
  ['quantity', 'copies', 'Print', 'copies.', ['twenty four', 'twenty five'], ['24', '25']]
]
const rows = []
fs.mkdirSync('clips/detail-v1', {recursive: true})
for (const voice of voices) {
  for (const [kind, pair, left, right, values, targets = values] of pairs) {
    values.forEach((value, i) => {
      const id = [voice, pair, i].join('-')
      const spoken = [left, value, right].join(' ')
      const target = [left, targets[i], right].join(' ')
      const audio = Buffer.from(speech.speak(spoken, {
        rawdata: 'buffer', speed: 155, voice: 'en/' + voice
      }))
      audio.writeUInt32LE(audio.length - 8, 4)
      audio.writeUInt32LE(audio.length - 44, 40)
      fs.writeFileSync('clips/detail-v1/' + id + '.wav', audio)
      rows.push({id, spoken, target, voice, kind, pair, left, right,
                 sha256: crypto.createHash('sha256').update(audio).digest('hex')})
    })
  }
}
if (new Set(rows.map(row => row.sha256)).size !== rows.length) throw Error('Repeated recording')
fs.writeFileSync('detail-v1.json', JSON.stringify(rows, null, 2) + '\n')
