// Public-domain demo scores (MusicXML) so Singphony works out of the box

export const DEMO_MELODY_XML = `<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1">
  <work><work-title>歡樂頌 (單旋律練唱示範)</work-title></work>
  <part-list>
    <score-part id="P1"><part-name>Vocal Melody</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>2</divisions>
        <key><fifths>0</fifths></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
      </attributes>
      <sound tempo="96"/>
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>2</duration><lyric><text>歡</text></lyric></note>
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>2</duration><lyric><text>樂</text></lyric></note>
      <note><pitch><step>F</step><octave>4</octave></pitch><duration>2</duration><lyric><text>女</text></lyric></note>
      <note><pitch><step>G</step><octave>4</octave></pitch><duration>2</duration><lyric><text>神</text></lyric></note>
    </measure>
    <measure number="2">
      <note><pitch><step>G</step><octave>4</octave></pitch><duration>2</duration><lyric><text>聖</text></lyric></note>
      <note><pitch><step>F</step><octave>4</octave></pitch><duration>2</duration><lyric><text>潔</text></lyric></note>
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>2</duration><lyric><text>美</text></lyric></note>
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>2</duration><lyric><text>麗</text></lyric></note>
    </measure>
    <measure number="3">
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>2</duration><lyric><text>燦</text></lyric></note>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>2</duration><lyric><text>爛</text></lyric></note>
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>2</duration><lyric><text>光</text></lyric></note>
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>2</duration><lyric><text>芒</text></lyric></note>
    </measure>
    <measure number="4">
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>3</duration><lyric><text>照</text></lyric></note>
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>1</duration><lyric><text>大</text></lyric></note>
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>4</duration><lyric><text>地</text></lyric></note>
    </measure>
    <measure number="5">
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>2</duration><lyric><text>我</text></lyric></note>
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>2</duration><lyric><text>們</text></lyric></note>
      <note><pitch><step>F</step><octave>4</octave></pitch><duration>2</duration><lyric><text>心</text></lyric></note>
      <note><pitch><step>G</step><octave>4</octave></pitch><duration>2</duration><lyric><text>中</text></lyric></note>
    </measure>
    <measure number="6">
      <note><pitch><step>G</step><octave>4</octave></pitch><duration>2</duration><lyric><text>充</text></lyric></note>
      <note><pitch><step>F</step><octave>4</octave></pitch><duration>2</duration><lyric><text>滿</text></lyric></note>
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>2</duration><lyric><text>熱</text></lyric></note>
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>2</duration><lyric><text>情</text></lyric></note>
    </measure>
    <measure number="7">
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>2</duration><lyric><text>來</text></lyric></note>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>2</duration><lyric><text>到</text></lyric></note>
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>2</duration><lyric><text>妳</text></lyric></note>
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>2</duration><lyric><text>的</text></lyric></note>
    </measure>
    <measure number="8">
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>3</duration><lyric><text>聖</text></lyric></note>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><lyric><text>殿</text></lyric></note>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><lyric><text>裡</text></lyric></note>
    </measure>
  </part>
</score-partwise>`;

export const DEMO_SATB_XML = `<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1">
  <work><work-title>四部聖詠 (SATB + 鋼琴分部示範)</work-title></work>
  <part-list>
    <score-part id="P1"><part-name>Soprano (女高音)</part-name></score-part>
    <score-part id="P2"><part-name>Alto (女低音)</part-name></score-part>
    <score-part id="P3"><part-name>Tenor (男高音)</part-name></score-part>
    <score-part id="P4"><part-name>Bass (男低音)</part-name></score-part>
    <score-part id="P5"><part-name>Piano Accomp</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes><divisions>1</divisions><key><fifths>0</fifths></key><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
      <sound tempo="76"/>
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>1</duration></note>
      <note><pitch><step>G</step><octave>4</octave></pitch><duration>1</duration></note>
      <note><pitch><step>A</step><octave>4</octave></pitch><duration>1</duration></note>
      <note><pitch><step>G</step><octave>4</octave></pitch><duration>1</duration></note>
    </measure>
    <measure number="2">
      <note><pitch><step>C</step><octave>5</octave></pitch><duration>2</duration></note>
      <note><pitch><step>B</step><octave>4</octave></pitch><duration>2</duration></note>
    </measure>
    <measure number="3">
      <note><pitch><step>A</step><octave>4</octave></pitch><duration>1</duration></note>
      <note><pitch><step>F</step><octave>4</octave></pitch><duration>1</duration></note>
      <note><pitch><step>G</step><octave>4</octave></pitch><duration>2</duration></note>
    </measure>
    <measure number="4">
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>4</duration></note>
    </measure>
  </part>
  <part id="P2">
    <measure number="1">
      <attributes><divisions>1</divisions></attributes>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration></note>
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>1</duration></note>
      <note><pitch><step>F</step><octave>4</octave></pitch><duration>1</duration></note>
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>1</duration></note>
    </measure>
    <measure number="2">
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>2</duration></note>
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>2</duration></note>
    </measure>
    <measure number="3">
      <note><pitch><step>F</step><octave>4</octave></pitch><duration>1</duration></note>
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>1</duration></note>
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>2</duration></note>
    </measure>
    <measure number="4">
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration></note>
    </measure>
  </part>
  <part id="P3">
    <measure number="1">
      <attributes><divisions>1</divisions></attributes>
      <note><pitch><step>G</step><octave>3</octave></pitch><duration>1</duration></note>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration></note>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration></note>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration></note>
    </measure>
    <measure number="2">
      <note><pitch><step>A</step><octave>3</octave></pitch><duration>2</duration></note>
      <note><pitch><step>G</step><octave>3</octave></pitch><duration>2</duration></note>
    </measure>
    <measure number="3">
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration></note>
      <note><pitch><step>A</step><octave>3</octave></pitch><duration>1</duration></note>
      <note><pitch><step>B</step><octave>3</octave></pitch><duration>2</duration></note>
    </measure>
    <measure number="4">
      <note><pitch><step>G</step><octave>3</octave></pitch><duration>4</duration></note>
    </measure>
  </part>
  <part id="P4">
    <measure number="1">
      <attributes><divisions>1</divisions></attributes>
      <note><pitch><step>C</step><octave>3</octave></pitch><duration>1</duration></note>
      <note><pitch><step>C</step><octave>3</octave></pitch><duration>1</duration></note>
      <note><pitch><step>F</step><octave>3</octave></pitch><duration>1</duration></note>
      <note><pitch><step>C</step><octave>3</octave></pitch><duration>1</duration></note>
    </measure>
    <measure number="2">
      <note><pitch><step>A</step><octave>2</octave></pitch><duration>2</duration></note>
      <note><pitch><step>G</step><octave>2</octave></pitch><duration>2</duration></note>
    </measure>
    <measure number="3">
      <note><pitch><step>F</step><octave>2</octave></pitch><duration>1</duration></note>
      <note><pitch><step>D</step><octave>3</octave></pitch><duration>1</duration></note>
      <note><pitch><step>G</step><octave>2</octave></pitch><duration>2</duration></note>
    </measure>
    <measure number="4">
      <note><pitch><step>C</step><octave>3</octave></pitch><duration>4</duration></note>
    </measure>
  </part>
  <part id="P5">
    <measure number="1">
      <attributes><divisions>1</divisions><staves>2</staves></attributes>
      <note><pitch><step>C</step><octave>3</octave></pitch><duration>2</duration></note>
      <note><chord/><pitch><step>E</step><octave>3</octave></pitch><duration>2</duration></note>
      <note><chord/><pitch><step>G</step><octave>3</octave></pitch><duration>2</duration></note>
      <note><pitch><step>F</step><octave>3</octave></pitch><duration>2</duration></note>
      <note><chord/><pitch><step>A</step><octave>3</octave></pitch><duration>2</duration></note>
      <note><chord/><pitch><step>C</step><octave>4</octave></pitch><duration>2</duration></note>
    </measure>
    <measure number="2">
      <note><pitch><step>A</step><octave>2</octave></pitch><duration>2</duration></note>
      <note><chord/><pitch><step>E</step><octave>3</octave></pitch><duration>2</duration></note>
      <note><pitch><step>G</step><octave>2</octave></pitch><duration>2</duration></note>
      <note><chord/><pitch><step>D</step><octave>3</octave></pitch><duration>2</duration></note>
    </measure>
    <measure number="3">
      <note><pitch><step>F</step><octave>2</octave></pitch><duration>2</duration></note>
      <note><chord/><pitch><step>C</step><octave>3</octave></pitch><duration>2</duration></note>
      <note><pitch><step>G</step><octave>2</octave></pitch><duration>2</duration></note>
      <note><chord/><pitch><step>D</step><octave>3</octave></pitch><duration>2</duration></note>
    </measure>
    <measure number="4">
      <note><pitch><step>C</step><octave>3</octave></pitch><duration>4</duration></note>
      <note><chord/><pitch><step>E</step><octave>3</octave></pitch><duration>4</duration></note>
      <note><chord/><pitch><step>G</step><octave>3</octave></pitch><duration>4</duration></note>
    </measure>
  </part>
</score-partwise>`;
