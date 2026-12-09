"""Catálogos oficiales del Ministerio de Hacienda de El Salvador para el Portal Django."""

DEPARTAMENTOS = [
    ("01", "01 - Ahuachapán"),
    ("02", "02 - Santa Ana"),
    ("03", "03 - Sonsonate"),
    ("04", "04 - Chalatenango"),
    ("05", "05 - La Libertad"),
    ("06", "06 - San Salvador"),
    ("07", "07 - Cuscatlán"),
    ("08", "08 - La Paz"),
    ("09", "09 - Cabañas"),
    ("10", "10 - San Vicente"),
    ("11", "11 - Usulután"),
    ("12", "12 - San Miguel"),
    ("13", "13 - Morazán"),
    ("14", "14 - La Unión"),
]

MUNICIPIOS_BY_DEPT = {
    "01": [
        {"code": "0101", "name": "Ahuachapán"},
        {"code": "0102", "name": "Apaneca"},
        {"code": "0103", "name": "Atiquizaya"},
        {"code": "0104", "name": "Concepción de Ataco"},
        {"code": "0105", "name": "El Refugio"},
        {"code": "0106", "name": "Guaymango"},
        {"code": "0107", "name": "Jujutla"},
        {"code": "0108", "name": "San Francisco Menéndez"},
        {"code": "0109", "name": "San Lorenzo"},
        {"code": "0110", "name": "San Pedro Puxtla"},
        {"code": "0111", "name": "Tacuba"},
        {"code": "0112", "name": "Turín"},
    ],
    "02": [
        {"code": "0210", "name": "Santa Ana"},
        {"code": "0201", "name": "Candelaria de la Frontera"},
        {"code": "0202", "name": "Coatepeque"},
        {"code": "0203", "name": "Chalchuapa"},
        {"code": "0204", "name": "El Congo"},
        {"code": "0205", "name": "El Porvenir"},
        {"code": "0206", "name": "Masahuat"},
        {"code": "0207", "name": "Metapán"},
        {"code": "0208", "name": "San Antonio Pajonal"},
        {"code": "0209", "name": "San Sebastián Salitrillo"},
        {"code": "0211", "name": "Santa Rosa Guachipilín"},
        {"code": "0212", "name": "Santiago de la Frontera"},
        {"code": "0213", "name": "Texistepeque"},
    ],
    "03": [
        {"code": "0315", "name": "Sonsonate"},
        {"code": "0301", "name": "Acajutla"},
        {"code": "0302", "name": "Armenia"},
        {"code": "0303", "name": "Caluco"},
        {"code": "0304", "name": "Cuisnahuat"},
        {"code": "0305", "name": "Santa Isabel Ishuatán"},
        {"code": "0306", "name": "Izalco"},
        {"code": "0307", "name": "Juayúa"},
        {"code": "0308", "name": "Nahuizalco"},
        {"code": "0309", "name": "Nahulingo"},
        {"code": "0310", "name": "Salcoatitán"},
        {"code": "0311", "name": "San Antonio del Monte"},
        {"code": "0312", "name": "San Julián"},
        {"code": "0313", "name": "Santa Catarina Masahuat"},
        {"code": "0314", "name": "Santo Domingo de Guzmán"},
        {"code": "0316", "name": "Sonzacate"},
    ],
    "04": [
        {"code": "0407", "name": "Chalatenango"},
        {"code": "0401", "name": "Agua Caliente"},
        {"code": "0412", "name": "La Palma"},
        {"code": "0416", "name": "Nueva Concepción"},
        {"code": "0433", "name": "Tejutla"},
    ],
    "05": [
        {"code": "0511", "name": "Santa Tecla"},
        {"code": "0501", "name": "Antiguo Cuscatlán"},
        {"code": "0502", "name": "Ciudad Arce"},
        {"code": "0503", "name": "Colón"},
        {"code": "0509", "name": "La Libertad"},
        {"code": "0510", "name": "Nuevo Cuscatlán"},
        {"code": "0512", "name": "Quezaltepeque"},
        {"code": "0515", "name": "San Juan Opico"},
        {"code": "0522", "name": "Zaragoza"},
    ],
    "06": [
        {"code": "0614", "name": "San Salvador"},
        {"code": "0601", "name": "Aguilares"},
        {"code": "0602", "name": "Apopa"},
        {"code": "0603", "name": "Ayutuxtepeque"},
        {"code": "0604", "name": "Cuscatancingo"},
        {"code": "0605", "name": "El Paisnal"},
        {"code": "0606", "name": "Guazapa"},
        {"code": "0607", "name": "Ilopango"},
        {"code": "0608", "name": "Mejicanos"},
        {"code": "0609", "name": "Nejapa"},
        {"code": "0610", "name": "Panchimalco"},
        {"code": "0611", "name": "Rosario de Mora"},
        {"code": "0612", "name": "San Marcos"},
        {"code": "0613", "name": "San Martín"},
        {"code": "0615", "name": "Santiago Texacuangos"},
        {"code": "0616", "name": "Santo Tomás"},
        {"code": "0617", "name": "Soyapango"},
        {"code": "0618", "name": "Tonacatepeque"},
        {"code": "0619", "name": "Ciudad Delgado"},
    ],
    "07": [
        {"code": "0702", "name": "Cojutepeque"},
        {"code": "0701", "name": "Candelaria"},
        {"code": "0715", "name": "Suchitoto"},
        {"code": "0710", "name": "San Pedro Perulapán"},
    ],
    "08": [
        {"code": "0821", "name": "Zacatecoluca"},
        {"code": "0805", "name": "Olocuilta"},
        {"code": "0813", "name": "San Luis Talpa"},
        {"code": "0822", "name": "San Luis La Herradura"},
    ],
    "09": [
        {"code": "0906", "name": "Sensuntepeque"},
        {"code": "0903", "name": "Ilobasco"},
    ],
    "10": [
        {"code": "1010", "name": "San Vicente"},
        {"code": "1001", "name": "Apastepeque"},
        {"code": "1011", "name": "Tecoluca"},
    ],
    "11": [
        {"code": "1123", "name": "Usulután"},
        {"code": "1102", "name": "Berlín"},
        {"code": "1108", "name": "Jiquilisco"},
        {"code": "1109", "name": "Jucuapa"},
        {"code": "1121", "name": "Santiago de María"},
    ],
    "12": [
        {"code": "1217", "name": "San Miguel"},
        {"code": "1201", "name": "Carolina"},
        {"code": "1202", "name": "Ciudad Barrios"},
        {"code": "1203", "name": "Comacarán"},
        {"code": "1204", "name": "Chapeltique"},
        {"code": "1205", "name": "Chinameca"},
        {"code": "1206", "name": "Chirilagua"},
        {"code": "1207", "name": "El Tránsito"},
        {"code": "1208", "name": "Lolotique"},
        {"code": "1209", "name": "Moncagua"},
        {"code": "1210", "name": "Nueva Guadalupe"},
        {"code": "1212", "name": "Quelepa"},
        {"code": "1215", "name": "San Jorge"},
        {"code": "1218", "name": "San Rafael Oriente"},
        {"code": "1220", "name": "Uluazapa"},
    ],
    "13": [
        {"code": "1319", "name": "San Francisco Gotera"},
        {"code": "1303", "name": "Corinto"},
        {"code": "1312", "name": "Jocoro"},
        {"code": "1315", "name": "Osicala"},
        {"code": "1316", "name": "Perquín"},
    ],
    "14": [
        {"code": "1408", "name": "La Unión"},
        {"code": "1401", "name": "Anamorós"},
        {"code": "1404", "name": "Conchagua"},
        {"code": "1412", "name": "Pasaquina"},
        {"code": "1416", "name": "Santa Rosa de Lima"},
    ],
}

TIPOS_DTE = [
    ("01", "01 - Factura Electrónica (v2)"),
    ("03", "03 - Comprobante de Crédito Fiscal - CCF (v4)"),
    ("04", "04 - Nota de Remisión (v4)"),
    ("05", "05 - Nota de Crédito (v4)"),
    ("06", "06 - Nota de Débito (v4)"),
    ("07", "07 - Comprobante de Retención (v2)"),
    ("11", "11 - Factura de Exportación (v3)"),
    ("14", "14 - Factura de Sujeto Excluido (v2)"),
    ("15", "15 - Comprobante de Donación (v2)"),
]

TIPOS_EVENTO_DTE2 = [
    ("18", "18 - Evento de Retorno (ERET v1)"),
    ("17", "17 - Evento de Operaciones Especiales (EOP v1)"),
]

# CAT-023 Operaciones Especiales (para Evento 17 EOP)
OPERACIONES_ESPECIALES = [
    ("02", "02 - Factura de venta simplificada (FVS)"),
    ("97", "97 - Comprobantes de Control Interno"),
]

# CAT-031 INCOTERMS (2 dígitos oficiales para FEX v3)
INCOTERMS = [
    ("01", "01 - EXW (En fábrica)"),
    ("02", "02 - FCA (Libre transportista)"),
    ("03", "03 - CPT (Transporte pagado hasta)"),
    ("04", "04 - CIP (Transporte y seguro pagado hasta)"),
    ("05", "05 - DAP (Entrega en el lugar)"),
    ("06", "06 - DPU (Entregado en el lugar descargado)"),
    ("07", "07 - DDP (Entrega con impuestos pagados)"),
    ("08", "08 - FAS (Libre al costado del buque)"),
    ("09", "09 - FOB (Libre a bordo)"),
    ("10", "10 - CFR (Costo y flete)"),
    ("11", "11 - CIF (Costo, seguro y flete)"),
]

# CAT-033 Tipo de Régimen (FEX v3 / ERET v1)
TIPOS_REGIMEN = [
    ("EX-1", "EX-1 - Exportación Definitiva"),
    ("EX-2", "EX-2 - Exportación Temporal"),
    ("EX-3", "EX-3 - Reexportación"),
    ("TA-1", "TA-1 - Tránsito Aduanero"),
]

# CAT-006 Retención IVA MH (para CR 07 v2)
CODIGOS_RETENCION_MH = [
    ("22", "22 - Retención IVA 1%"),
    ("C4", "C4 - Retención IVA 13%"),
    ("C9", "C9 - Otras retenciones IVA casos especiales"),
]

FORMAS_PAGO = [
    ("01", "01 - Billetes y monedas"),
    ("02", "02 - Tarjeta Débito"),
    ("03", "03 - Tarjeta Crédito"),
    ("04", "04 - Cheque"),
    ("05", "05 - Transferencia / Depósito Bancario"),
    ("08", "08 - Dinero electrónico"),
    ("09", "09 - Monedero electrónico"),
    ("11", "11 - Bitcoin"),
    ("13", "13 - Cuentas por pagar del receptor"),
    ("99", "99 - Otros"),
]

MOTIVOS_CONTINGENCIA = [
    ("1", "1 - No disponibilidad de sistema del MH"),
    ("2", "2 - No disponibilidad de sistema del emisor"),
    ("3", "3 - Falla en el suministro de servicio de Internet del Emisor"),
    ("4", "4 - Falla en el suministro de energía eléctrica del emisor"),
    ("5", "5 - Otro"),
]

TIPOS_ANULACION = [
    (1, "1 - Error en la información del DTE a invalidar (Responsabilidad emisor)"),
    (2, "2 - Rescindir de la operación realizada (Solicitud receptor)"),
    (3, "3 - Otro"),
]

TIPOS_DOCUMENTO = [
    ("13", "13 - DUI"),
    ("36", "36 - NIT"),
    ("03", "03 - Pasaporte"),
    ("37", "37 - Otro / Carnet"),
]

CANALES_COMERCIALES = [
    ("HYBRID", "Híbrido (API POS + Portal Web SaaS)"),
    ("API_ONLY", "Solo API (Integración POS / ERP Externo)"),
    ("SAAS_WEB", "Solo Portal Web SaaS (Sin POS propio)"),
]
