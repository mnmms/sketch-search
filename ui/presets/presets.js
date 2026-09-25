// 검색 예시(프리셋) 목록. 일시적으로 장/단스탠드만 검색 가능하므로 나머지는 enabled: false(비활성 표시).
// 주석 처리한 항목은 목록에서 제외된 것.
window.PRESETS = [
  { id: "floor-stand", label: "장스탠드",  file: "presets/floor-stand.svg", enabled: true },
  { id: "table-stand", label: "단스탠드",  file: "presets/table-stand.svg", enabled: true },
  { id: "pendant",     label: "펜던트 조명", file: "presets/pendant.svg",     enabled: false },
  // { id: "wall",     label: "벽등",       file: "presets/wall.svg",        enabled: false },
  { id: "ceiling",     label: "천장등",     file: "presets/ceiling.svg",     enabled: false },
  { id: "mood",        label: "무드등",     file: "presets/mood.svg",        enabled: false },
];
