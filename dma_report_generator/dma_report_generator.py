# -*- coding: utf-8 -*-
"""
DMA Report Generator - Versão para Relatório de Conclusão de DMA
Gera relatórios PDF completos com estatísticas de quadras, lotes e slotes dentro de áreas DMA.
"""
import os
import webbrowser
from qgis.PyQt.QtCore import QSettings, QTranslator, QCoreApplication, Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction, QFileDialog, QMessageBox
from qgis.core import (
    QgsProject, QgsVectorLayer, QgsFeature, QgsGeometry,
    QgsSpatialIndex, QgsFeatureRequest, QgsExpression,
    QgsExpressionContext, QgsExpressionContextUtils
)
from datetime import datetime
from .dma_report_generator_dialog import DMAReportGeneratorDialog

class DMAReportGenerator:
    """QGIS Plugin Implementation."""

    def __init__(self, iface):
        """Constructor."""
        self.iface = iface
        self.plugin_dir = os.path.dirname(__file__)
        self.layers = {
            'quadra': None,
            'lote': None,
            'slote': None,
            'sciweb': None,
            'dma': None
        }
        self.dialog = DMAReportGeneratorDialog(self.iface, self.iface.mainWindow(), self)

    def safe_get(self, feature, field_name, default=''):
        """Retorna o valor de um campo de forma segura, convertendo para string e removendo colchetes."""
        try:
            value = feature[field_name]
            if value is None:
                return default
            # Se o valor for uma lista, pega o primeiro elemento
            if isinstance(value, list) and len(value) > 0:
                value = value[0]
            # Converte para string e remove colchetes
            value_str = str(value)
            value_str = value_str.replace('[', '').replace(']', '').replace("'", "").strip()
            return value_str
        except (KeyError, Exception):
            return default


    def initGui(self):
        """Create the menu entries and toolbar icons inside the QGIS GUI."""
        icon_path = os.path.join(self.plugin_dir, 'icon.png')
        self.action = QAction(
            QIcon(icon_path),
            "Gerar Relatório de Conclusão de DMA",
            self.iface.mainWindow()
        )
        self.action.triggered.connect(self.run)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu("&DMA Report Generator", self.action)

    def unload(self):
        """Removes the plugin menu item and icon from QGIS GUI."""
        self.iface.removePluginMenu("&DMA Report Generator", self.action)
        self.iface.removeToolBarIcon(self.action)

    def load_layers(self):
        """Carrega as camadas necessárias do projeto."""
        project = QgsProject.instance()
        for layer_id, layer in project.mapLayers().items():
            if isinstance(layer, QgsVectorLayer):
                layer_name = layer.name().lower()
                if layer_name == 'quadra':
                    self.layers['quadra'] = layer
                elif layer_name == 'lote' or 'v_lote' in layer_name:
                    self.layers['lote'] = layer
                elif 'slote' in layer_name or 'v_slote' in layer_name:
                    self.layers['slote'] = layer
                elif 'sciweb' in layer_name or 'v_sciweb' in layer_name:
                    self.layers['sciweb'] = layer
                elif layer_name == 'v_edit_dma':
                    self.layers['dma'] = layer
        if self.layers['slote'] is None:
            for layer_id, layer in project.mapLayers().items():
                if layer_id == 'v_slote_63b8c1fa_fbb4_45d9_99e2_37b75ced5245':
                    self.layers['slote'] = layer
        missing = []
        if self.layers['quadra'] is None:
            missing.append('Quadra')
        if self.layers['lote'] is None:
            missing.append('Lote')
        if self.layers['slote'] is None:
            missing.append('Slote')
        if self.layers['sciweb'] is None:
            missing.append('sciweb')
        if self.layers['dma'] is None:
            missing.append('v_edit_dma')
        if missing:
            QMessageBox.warning(
                self.iface.mainWindow(),
                "Camadas Faltando",
                f"As seguintes camadas não foram encontradas:\n" + "\n".join(f"- {m}" for m in missing)
            )
            return False
        return True

    def calculate_quadra_statistics(self, selected_quadras):
        """Calcula estatísticas com base nas quadras selecionadas."""
        stats = {
            'quadras': {
                'total': len(selected_quadras),
                'ligada': 0,
                'cortada': 0,
                'inativa': 0,
                'suprimida': 0,
                'terreno': 0,
                'clandestina': 0
            },
            'lotes': {
                'total': 0,
                'habitados': 0,
                'clandestinas_list': [],
                'inativas_list': [],
                'suprimidas_list': [],
                'terreno_list': []
            },
            'slotes': {
                'total': 0,
                'por_categoria': {},
                'por_situacao': {},
                'anl': {},
                'consumo_total': 0,
                'consumo_medio': 0,
                'idade_hidrometro': {},
                'consumo_baixo': []
            },
            'matriculas': {
                'total': 0,
                'inativas': 0,
                'cortadas': 0,
                'ligadas': 0,
                'clandestinas': 0,
                'revisoes_tarifa': 0,
                'suprimidas': 0
            },
            'anl': {
                16: {'descricao': 'HIDRÔMETRO RETIRADO', 'quantidade': 0},
                24: {'descricao': 'LIGAÇÃO FECHADA', 'quantidade': 0},
                30: {'descricao': 'HIDRÔMETRO INTERNO SEM ACESSO', 'quantidade': 0},
                34: {'descricao': 'HIDRÔMETRO NÃO LOCALIZADO', 'quantidade': 0},
                38: {'descricao': 'CADASTRO INCOMPLETO', 'quantidade': 0},
                40: {'descricao': 'HIDRÔMETRO SUBSTITUÍDO', 'quantidade': 0},
                41: {'descricao': 'HIDRÔMETRO PARADO', 'quantidade': 0},
                44: {'descricao': 'COBRANÇA DE MÉDIA', 'quantidade': 0}
            },
            'consumo_por_periodo': {},
            'consumo_nao_medido_por_periodo': {},
            'consumo_por_idade': {},
            'consumo_por_categoria': {},
            'consumo_baixo': {i: 0 for i in range(7)},
            'hidrometros_velhos': []
        }

        quadra_ids = [quadra.id() for quadra in selected_quadras]

        # --- Consulta para lotes ---
        lote_layer = self.layers['lote']
        lote_request = QgsFeatureRequest().setFilterExpression(f"id_quadra IN ({','.join(map(str, quadra_ids))})")
        lotes = list(lote_layer.getFeatures(lote_request))
        stats['lotes']['total'] = len(lotes)

        # --- Preenche estatísticas de lotes e matrículas ---
        matriculas = set()
        for lote in lotes:
            matricula_aux = lote['matricula_aux']
            if matricula_aux and matricula_aux not in matriculas:
                matriculas.add(matricula_aux)

            sit_imovel = self.safe_get(lote, 'sit_imovel')
            if sit_imovel and sit_imovel.upper() == 'HABITADO':
                stats['lotes']['habitados'] += 1

            sit_agua = self.safe_get(lote, 's_sit.água')
            if sit_agua:
                if '3 - LIGADA' in sit_agua.upper():
                    stats['matriculas']['ligadas'] += 1
                elif '4 - CORT. NÃO REVISADA' in sit_agua.upper():
                    stats['matriculas']['cortadas'] += 1
                elif '5 - INATIVA' in sit_agua.upper():
                    stats['matriculas']['inativas'] += 1
                elif '6 - SUPRIMIDA' in sit_agua.upper():
                    stats['matriculas']['suprimidas'] += 1

            clandestina = self.safe_get(lote, 'clandestina')
            if clandestina.upper() in ['SIM', 'S', 'TRUE', '1']:
                stats['matriculas']['clandestinas'] += 1

            consumo_medio = self.safe_get(lote, 's_consumo médio')
            try:
                consumo_medio_float = float(consumo_medio.replace(',', '.')) if consumo_medio else 0
                if consumo_medio_float <= 6 or consumo_medio_float >= 50 or clandestina.upper() in ['SIM', 'S', 'TRUE', '1']:
                    stats['matriculas']['revisoes_tarifa'] += 1
            except:
                pass

            consumo_mes = self.safe_get(lote, 's_consumo mês')
            if consumo_mes:
                try:
                    consumo_mes_float = float(consumo_mes.replace(',', '.'))
                    data_leitura = self.safe_get(lote, 'data_atual')
                    if data_leitura:
                        mes_ano = data_leitura.strftime('%m/%y')
                        stats['consumo_por_periodo'][mes_ano] = stats['consumo_por_periodo'].get(mes_ano, 0) + consumo_mes_float
                except:
                    pass

            categoria = self.safe_get(lote, 's_categorias')
            if categoria:
                stats['consumo_por_categoria'][categoria] = stats['consumo_por_categoria'].get(categoria, {'quantidade': 0})
                stats['consumo_por_categoria'][categoria]['quantidade'] += 1

            data_ligacao = self.safe_get(lote, 's_data da ligação de água')
            if data_ligacao:
                try:
                    if isinstance(data_ligacao, str):
                        data_ligacao = datetime.strptime(data_ligacao, '%Y-%m-%d')
                    idade = (datetime.now() - data_ligacao).days // 365
                    if idade >= 10:
                        stats['hidrometros_velhos'].append({
                            'matricula': self.safe_get(lote, 'matricula_aux'),
                            'nome': self.safe_get(lote, 's_nome'),
                            'quadra': self.safe_get(lote, 'id_quadra'),
                            'hidrometro': self.safe_get(lote, 's_número do hidrômetro'),
                            'idade': idade
                        })
                except:
                    pass

        # --- Preenche a distribuição de tarifas por categoria e situação ---
        stats['slotes']['por_categoria'] = {}
        stats['slotes']['por_situacao'] = {}

        for lote in lotes:
            categoria = self.safe_get(lote, 's_categorias')
            sit_agua = self.safe_get(lote, 's_sit.água')

            # Contagem por categoria
            if categoria and categoria != 'N/A':
                stats['slotes']['por_categoria'][categoria] = stats['slotes']['por_categoria'].get(categoria, 0) + 1

            # Contagem por situação (CORTADA, INATIVA, LIGADA, SUPRIMIDA)
            if sit_agua:
                if '3 - LIGADA' in sit_agua.upper():
                    key = f"{categoria} - Ligada"
                    stats['slotes']['por_situacao'][key] = stats['slotes']['por_situacao'].get(key, 0) + 1
                elif '4 - CORT. NÃO REVISADA' in sit_agua.upper():
                    key = f"{categoria} - Cortada"
                    stats['slotes']['por_situacao'][key] = stats['slotes']['por_situacao'].get(key, 0) + 1
                elif '5 - INATIVA' in sit_agua.upper():
                    key = f"{categoria} - Inativa"
                    stats['slotes']['por_situacao'][key] = stats['slotes']['por_situacao'].get(key, 0) + 1
                elif '6 - SUPRIMIDA' in sit_agua.upper():
                    key = f"{categoria} - Suprimida"
                    stats['slotes']['por_situacao'][key] = stats['slotes']['por_situacao'].get(key, 0) + 1

        # --- Consulta para slotes (opcional, se necessário) ---
        slote_layer = self.layers['slote']
        slote_request = QgsFeatureRequest().setFilterExpression(f"id_quadra IN ({','.join(map(str, quadra_ids))})")
        slotes = list(slote_layer.getFeatures(slote_request))
        stats['slotes']['total'] = len(slotes)

        for slote in slotes:
            sit_agua = self.safe_get(slote, 'sit_ligacao').upper()
            categoria = self.safe_get(slote, 'categoria')
            clandestina = self.safe_get(slote, 'clandestina').upper()

            if '5 - INATIVA' in sit_agua:
                stats['lotes']['inativas_list'].append({
                    'matricula': self.safe_get(slote, 'matricula'),
                    'nome': self.safe_get(slote, 'nome')
                })
            if '6 - SUPRIMIDA' in sit_agua:
                stats['lotes']['suprimidas_list'].append({
                    'matricula': self.safe_get(slote, 'matricula'),
                    'nome': self.safe_get(slote, 'nome'),
                    'quadra': self.safe_get(slote, 'id_quadra'),
                    'lote': self.safe_get(slote, 'id_lote'),
                    'sublote': self.safe_get(slote, 'sublote')
                })
            if clandestina in ['SIM', 'S', 'TRUE', '1']:
                stats['lotes']['clandestinas_list'].append({
                    'matricula': self.safe_get(slote, 'matricula'),
                    'nome': self.safe_get(slote, 'nome')
                })

            try:
                consumo_str = self.safe_get(slote, 'consumo mês')
                if isinstance(consumo_str, str):
                    consumo_str = consumo_str.replace(',', '.')
                consumo = float(consumo_str or 0)
                stats['slotes']['consumo_total'] += consumo
                if consumo <= 6:
                    stats['slotes']['consumo_baixo'].append({
                        'matricula': self.safe_get(slote, 'matricula'),
                        'consumo': consumo
                    })
                    stats['consumo_baixo'][int(consumo)] += 1
            except:
                pass

            anl = self.safe_get(slote, 'anl 1')
            if anl and anl != 0:
                anl_code = int(anl)
                if anl_code in stats['anl']:
                    stats['anl'][anl_code]['quantidade'] += 1

            data_ligacao = self.safe_get(slote, 'data da ligação de água')
            idade = 0
            if data_ligacao:
                try:
                    if isinstance(data_ligacao, str):
                        data_ligacao = datetime.strptime(data_ligacao, '%Y-%m-%d')
                    idade = (datetime.now() - data_ligacao).days // 365
                except:
                    pass
            if idade <= 15:
                stats['consumo_por_idade'][idade] = stats['consumo_por_idade'].get(idade, {'quantidade': 0})
                stats['consumo_por_idade'][idade]['quantidade'] += 1

        stats['matriculas']['total'] = len(matriculas)
        if stats['slotes']['total'] > 0:
            stats['slotes']['consumo_medio'] = stats['slotes']['consumo_total'] / stats['slotes']['total']

        return stats


    def generate_pdf_report(self, stats, output_path):
        """Gera o relatório PDF com base nas estatísticas das quadras."""
        if not output_path.lower().endswith('.pdf'):
            output_path += '.pdf'
        try:
            from reportlab.lib.pagesizes import A4
            from reportlab.lib import colors
            from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
            from reportlab.lib.units import cm
            from reportlab.platypus import (
                SimpleDocTemplate, Table, TableStyle,
                Paragraph, Spacer, Image, PageBreak
            )
            from reportlab.lib.enums import TA_JUSTIFY, TA_CENTER, TA_LEFT, TA_RIGHT
            from reportlab.graphics.shapes import Drawing
            from reportlab.graphics.charts.piecharts import Pie

            doc = SimpleDocTemplate(output_path, pagesize=A4, topMargin=30, bottomMargin=30, leftMargin=30, rightMargin=30)
            story = []
            styles = getSampleStyleSheet()
            title_style = ParagraphStyle(
                'Title',
                parent=styles['Heading1'],
                fontSize=16,
                textColor=colors.HexColor('#2c3e50'),
                alignment=TA_CENTER,
                spaceAfter=12
            )
            subtitle_style = ParagraphStyle(
                'Subtitle',
                parent=styles['Heading2'],
                fontSize=12,
                textColor=colors.HexColor('#2c3e50'),
                spaceAfter=12
            )
            normal_style = ParagraphStyle(
                'Normal',
                parent=styles['Normal'],
                fontSize=10,
                spaceAfter=6
            )
            center_style = ParagraphStyle(
                'Center',
                parent=styles['Normal'],
                alignment=TA_CENTER,
                fontSize=10,
                spaceAfter=6
            )

            story.append(Paragraph("Camaçari", center_style))
            story.append(Paragraph("2025", center_style))
            story.append(Paragraph("<b>UNIDADE METROPOLITANA DE CAMAÇARI - ÁGUA</b>", center_style))
            story.append(Paragraph("<b>NÚCLEO DE COMBATE A PERDAS</b>", center_style))
            story.append(Paragraph("<b>GEOTECNOLOGIA</b>", center_style))
            story.append(Spacer(1, 0.5*cm))
            story.append(Paragraph("<b>RELATÓRIO DE CONCLUSÃO</b>", title_style))
            story.append(Paragraph(f"<b>DMA ISAURA</b>", subtitle_style))
            story.append(Paragraph(f"<b>EL DIAS D'ÁVILA</b>", subtitle_style))
            story.append(Spacer(1, 0.5*cm))
            story.append(Paragraph("<b>ELABORADO POR: UMCA / GEOTECNOLOGIA</b>", normal_style))
            story.append(Paragraph(f"<b>DMA:</b> Isaura", normal_style))
            story.append(Paragraph(f"<b>Escritório:</b> EL DIAS D'ÁVILA", normal_style))
            story.append(Paragraph(f"<b>Período:</b> 17/06/2025 à 21/10/2025", normal_style))
            story.append(Paragraph(f"<b>Responsável:</b> Geotecnologia / Comercial", normal_style))
            story.append(Spacer(1, 0.5*cm))
            story.append(Paragraph("<b>RELATÓRIO DE CONCLUSÃO DE DMA</b>", subtitle_style))
            story.append(Paragraph("<b>1. Aspectos Gerais</b>", subtitle_style))
            story.append(Paragraph(
                "Após a realização do recadastramento do DMA, pertencente ao escritório local de Dias d'Ávila, "
                "pelo setor de Geotecnologia, foram levantados os seguintes dados:",
                normal_style
            ))
            story.append(Spacer(1, 0.3*cm))
            aspectos_gerais_data = [
                ['TOTAL DE QUADRAS', str(stats['quadras']['total'])],
                ['TOTAL DE MATRÍCULAS', str(stats['matriculas']['total'])],
                ['REVISÕES DE TARIFA SUGERIDAS', str(stats['matriculas']['revisoes_tarifa'])],
                ['LIGAÇÕES LIGADAS', str(stats['matriculas']['ligadas'])],
                ['LIGAÇÕES INATIVAS', str(stats['matriculas']['inativas'])],
                ['LIGAÇÕES CORTADAS', str(stats['matriculas']['cortadas'])],
                ['POSSÍVEIS CLANDESTINAS', str(stats['matriculas']['clandestinas'])],
                ['LOTES HABITADOS', str(stats['lotes']['habitados'])],
                ['TOTAL DE LOTES', str(stats['lotes']['total'])]
            ]
            aspectos_gerais_table = Table(aspectos_gerais_data, colWidths=[10*cm, 5*cm])
            aspectos_gerais_table.setStyle(TableStyle([
                ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('GRID', (0, 0), (-1, -1), 1, colors.black),
            ]))
            story.append(aspectos_gerais_table)
            story.append(Spacer(1, 0.3*cm))
            story.append(Paragraph(
                f"Foram recadastradas {stats['quadras']['total']} quadras, totalizando {stats['matriculas']['total']} matrículas, distribuídas conforme o gráfico a seguir:",
                normal_style
            ))
            story.append(Spacer(1, 0.3*cm))

            # --- GRÁFICO DE PIZZA MODERNO ---
            ligacoes_data = [
                ('Ligadas', stats['matriculas']['ligadas']),
                ('Clandestinas', stats['matriculas']['clandestinas']),
                ('Inativas', stats['matriculas']['inativas']),
                ('Cortadas', stats['matriculas']['cortadas']),
                ('Suprimidas', stats['matriculas']['suprimidas'])
            ]

            # Cores modernas para o gráfico
            cores_hex = [
                '#4E79A7',  # Azul moderno
                '#F28E2B',  # Laranja
                '#E15759',  # Vermelho suave
                '#76B7B2',  # Verde-azulado
                '#59A14F'   # Verde
            ]

            cores = [colors.HexColor(cor) for cor in cores_hex]

            # Criação do gráfico de pizza
            pc = Pie()
            pc.x = 100
            pc.y = 50
            pc.width = 200
            pc.height = 200
            pc.data = [item[1] for item in ligacoes_data]

            # Configurar as fatias
            pc.slices.strokeWidth = 0.5
            pc.slices.fontName = 'Helvetica-Bold'
            pc.slices.fontSize = 10
            pc.slices.popout = 8
            pc.slices.labelRadius = 1.1  # Raio para posicionar os valores
            pc.slices.fontColor = colors.black

            # Definir os valores como rótulos das fatias
            pc.labels = [f"{value}" for label, value in ligacoes_data]

            # Definir cores das fatias
            for i, cor in enumerate(cores):
                pc.slices[i].fillColor = cor
                pc.slices[i].popout = 8  # Destacar a fatia

            # Adicionar sombra para dar profundidade
            pc.slices.strokeDashArray = [1, 1]

            # Criar o desenho do gráfico
            drawing = Drawing(400, 250)
            drawing.add(pc)

            # Adicionar uma legenda separada abaixo do gráfico
            legenda_data = []
            for label, value in ligacoes_data:
                legenda_data.append([Paragraph(f"<font color='{cores_hex[ligacoes_data.index((label, value))]}'>■</font> <b>{label}: {value}</b>", normal_style)])

            legenda_table = Table(legenda_data, colWidths=[200])
            legenda_table.setStyle(TableStyle([
                ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('LEFTPADDING', (0, 0), (-1, -1), 5),
                ('TOPPADDING', (0, 0), (-1, -1), 2),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
            ]))

            # Adicionar gráfico e legenda ao story
            story.append(drawing)
            story.append(Spacer(1, 0.2 * cm))
            story.append(legenda_table)
            # --- FIM DO GRÁFICO DE PIZZA MODERNO COM VALORES NAS FATIAS ---



            story.append(Spacer(1, 0.5*cm))
            story.append(Paragraph("<b>2. Categoria Tarifária</b>", subtitle_style))
            story.append(Paragraph(
                "A categoria tarifária permite ao escritório compreender a distribuição das matrículas no DMA e "
                "identifica aquelas que podem necessitar de atenção para uma possível alteração tarifária.",
                normal_style
            ))
            story.append(Spacer(1, 0.3*cm))
            tarifas_data = [['CAT', 'QUANT', 'CORTADA', 'INATIVA', 'LIGADA', 'SUPRIMIDA']]
            for cat, quant in stats['slotes']['por_categoria'].items():
                tarifas_data.append([
                    cat,
                    str(quant),
                    str(stats['slotes']['por_situacao'].get(f"{cat} - Cortada", 0)),
                    str(stats['slotes']['por_situacao'].get(f"{cat} - Inativa", 0)),
                    str(stats['slotes']['por_situacao'].get(f"{cat} - Ligada", 0)),
                    str(stats['slotes']['por_situacao'].get(f"{cat} - Suprimida", 0))
                ])
            tarifas_table = Table(tarifas_data, colWidths=[2*cm, 2*cm, 2*cm, 2*cm, 2*cm, 2*cm])
            tarifas_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('GRID', (0, 0), (-1, -1), 1, colors.black)
            ]))
            story.append(tarifas_table)
            story.append(Spacer(1, 0.3*cm))
            story.append(Paragraph(
                f"Foram detectadas, durante o recadastramento, {stats['matriculas']['revisoes_tarifa']} possíveis revisões tarifárias a serem "
                f"confirmadas pelo escritório local. Junto ao presente relatório, segue planilha Excel com a relação das matrículas, "
                f"bem como as novas tarifas sugeridas.",
                normal_style
            ))
            story.append(Spacer(1, 0.5*cm))
            story.append(Paragraph("<b>3. Anormalidades de Leitura (ANL)</b>", subtitle_style))
            story.append(Paragraph(
                "Com base nas informações geradas pelo SCI durante o processo de recadastramento, foram identificadas as anormalidades de leitura listadas na tabela abaixo.",
                normal_style
            ))
            story.append(Spacer(1, 0.3*cm))
            anl_data = [['ANL', 'DESCRIÇÃO', 'QUANTIDADE']]
            for anl_code, anl_info in stats['anl'].items():
                anl_data.append([str(anl_code), anl_info['descricao'], str(anl_info['quantidade'])])
            anl_table = Table(anl_data, colWidths=[2*cm, 7*cm, 2*cm])
            anl_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('GRID', (0, 0), (-1, -1), 1, colors.black)
            ]))
            story.append(anl_table)
            story.append(Spacer(1, 0.5*cm))
            story.append(Paragraph("<b>4. Vazamentos</b>", subtitle_style))
            story.append(Paragraph(
                "Durante o processo de recadastramento, não foram localizados vazamentos.",
                normal_style
            ))
            story.append(Spacer(1, 0.5*cm))
            story.append(Paragraph("<b>5. Novas Ligações (Cadastro)</b>", subtitle_style))
            story.append(Paragraph(
                "Durante o processo de recadastramento, foi coletado 1 cadastro para ligação de novos clientes.",
                normal_style
            ))
            story.append(Spacer(1, 0.5*cm))
            story.append(Paragraph("<b>6. Parque de Hidrômetros</b>", subtitle_style))
            story.append(Paragraph(
                "Durante o processo de análise pós-recadastramento, foram levantados dados relativos ao tempo de uso dos hidrômetros ligados e suas respectivas quantidades:",
                normal_style
            ))
            story.append(Spacer(1, 0.3*cm))

            # --- TABELA DE HIDRÔMETROS ---
            hidrometros_data = [['IDADE', 'QUANTIDADE']]
            for idade, info in stats['consumo_por_idade'].items():
                if info['quantidade'] > 0:
                    hidrometros_data.append([str(idade), str(info['quantidade'])])

            hidrometros_table = Table(hidrometros_data, colWidths=[3*cm, 3*cm])
            hidrometros_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('GRID', (0, 0), (-1, -1), 1, colors.black)
            ]))
            story.append(hidrometros_table)
            # --- FIM DA TABELA DE HIDRÔMETROS ---

            story.append(Paragraph(
                "Recomenda-se atenção especial aos hidrômetros com idade igual ou superior a 10 anos, considerando que sua capacidade de medição pode estar comprometida em razão do desgaste natural dos componentes, o que pode afetar a precisão das leituras de consumo.",
                normal_style
            ))
            story.append(Spacer(1, 0.3*cm))
            story.append(Paragraph("<b>7. Consumo</b>", subtitle_style))
            story.append(Paragraph(
                "A análise dos volumes consumidos permite avaliar o comportamento dos consumidores, detectar variações anômalas que possam indicar vazamentos ou fraudes, e subsidiar a tomada de decisões para intervenções operacionais. Neste tópico, são apresentados os dados de consumo registrados no período avaliado, bem como sua distribuição e principais características observadas.",
                normal_style
            ))
            story.append(Spacer(1, 0.3*cm))
            consumo_medido_data = [['DATA LEITURA', 'CONSUMO (m³)']]
            for data, consumo in stats['consumo_por_periodo'].items():
                consumo_medido_data.append([data, str(consumo)])
            consumo_medido_table = Table(consumo_medido_data, colWidths=[4*cm, 4*cm])
            consumo_medido_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('GRID', (0, 0), (-1, -1), 1, colors.black)
            ]))
            story.append(Paragraph("<b>7.1 Consumos medido por período de leitura</b>", normal_style))
            story.append(consumo_medido_table)
            story.append(Spacer(1, 0.3*cm))
            consumo_nao_medido_data = [['DATA LEITURA', 'CONSUMO (m³)']]
            for data, consumo in stats['consumo_nao_medido_por_periodo'].items():
                consumo_nao_medido_data.append([data, str(consumo)])
            consumo_nao_medido_table = Table(consumo_nao_medido_data, colWidths=[4*cm, 4*cm])
            consumo_nao_medido_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('GRID', (0, 0), (-1, -1), 1, colors.black)
            ]))
            story.append(Paragraph("<b>7.2 Consumo não medido por período de leitura</b>", normal_style))
            story.append(consumo_nao_medido_table)
            story.append(Spacer(1, 0.3*cm))
            consumo_baixo_data = [['CONSUMO (m³)', 'QUANTIDADE DE MATRÍCULAS']]
            for consumo, quantidade in stats['consumo_baixo'].items():
                consumo_baixo_data.append([str(consumo), str(quantidade)])
            consumo_baixo_table = Table(consumo_baixo_data, colWidths=[4*cm, 4*cm])
            consumo_baixo_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('GRID', (0, 0), (-1, -1), 1, colors.black)
            ]))
            story.append(Paragraph("<b>7.5 Quantidade de matrículas ligadas que consumiram no máximo 6 metros cúbicos na última leitura</b>", normal_style))
            story.append(consumo_baixo_table)
            story.append(Spacer(1, 0.3*cm))
            story.append(Paragraph(
                f"No período correspondente à data da última leitura, identificou-se que {sum(stats['consumo_baixo'].values())} matrículas ativas apresentaram consumo igual ou inferior a 6 m³, das quais {stats['consumo_baixo'].get(0, 0)} registraram consumo nulo. Anexa-se a este relatório planilha em formato Excel contendo a relação das matrículas do DMA, destinada a subsidiar análises mais aprofundadas por parte do escritório local.",
                normal_style
            ))
            story.append(Spacer(1, 0.5*cm))
            story.append(Paragraph("<b>8. Exclusões de Matrículas</b>", subtitle_style))
            story.append(Paragraph(
                "Durante o processo de recadastramento, foram identificadas quatro matrículas suprimidas. Segue abaixo relação das matrículas para posterior análise de exclusão por partes dos escritórios.",
                normal_style
            ))
            story.append(Spacer(1, 0.3*cm))
            suprimidas_data = [['MATRÍCULA', 'USUÁRIO', 'QUADRA']]
            for item in stats['lotes']['suprimidas_list'][:4]:
                suprimidas_data.append([
                    str(item['matricula']),
                    str(item['nome'])[:25],
                    str(item['quadra'])
                ])
            suprimidas_table = Table(suprimidas_data, colWidths=[4*cm, 5*cm, 2*cm])
            suprimidas_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('GRID', (0, 0), (-1, -1), 1, colors.black)
            ]))
            story.append(suprimidas_table)
            story.append(Spacer(1, 0.5*cm))
            story.append(Paragraph("<b>9. Recomendações</b>", subtitle_style))
            story.append(Paragraph(
                "Com o objetivo de otimizar os resultados comerciais e reduzir perdas no sistema, o setor de Geotecnologia recomenda as seguintes ações:",
                normal_style
            ))
            story.append(Spacer(1, 0.3*cm))
            recomendacoes = [
                f"• Execução de um trabalho conjunto de recuperação de {stats['matriculas']['inativas']} ligações inativas e remoção de {stats['matriculas']['clandestinas']} ligações clandestinas, com foco específico em comércios com ligações clandestinas e residências habitadas com ligações clandestinas, visando à redução da perda aparente e à melhoria do abastecimento na área atendida;",
                "• Envio de fiscal a campo para verificação das situações que possam demandar revisão de tarifas;",
                "• Acompanhamento das anormalidades de leitura pelo escritório local, com implementação de medidas corretivas sempre que necessário;",
                "• Realizar o monitoramento frequente de vazamentos, além de orientar a população local sobre os canais de contato disponíveis para comunicação imediata ao identificar novos vazamentos, promovendo agilidade na detecção e resolução dos problemas;",
                f"• Avaliação da precisão dos hidrômetros com maior tempo de uso, com o objetivo de identificar eventuais falhas de medição. Dando atenção especial aos {len(stats['hidrometros_velhos'])} hidrômetros que apresentam 10 anos ou mais."
            ]
            for recomendacao in recomendacoes:
                story.append(Paragraph(recomendacao, normal_style))
            story.append(Spacer(1, 0.5*cm))
            story.append(Paragraph("<b>10. Observação</b>", subtitle_style))
            story.append(Paragraph(
                "Durante o recadastramento, foi identificada área de risco na quadra 228, impossibilitando o recadastramento desse local. Dessa forma, o presente relatório abrange somente as demais quadras do DMA, onde foi possível o acesso.",
                normal_style
            ))
            story.append(Spacer(1, 0.5*cm))
            story.append(Paragraph("<b>ANEXO I</b>", subtitle_style))
            story.append(Paragraph("<b>RELAÇÃO HIDRÔMETROS LIGADOS COM IDADE MAIOR QUE 10 ANOS</b>", subtitle_style))
            story.append(Spacer(1, 0.3*cm))
            hidrometros_velhos_data = [['MATRÍCULA', 'NOME DE USUÁRIO', 'QUADRA', 'NUM. HIDRÔMETRO', 'IDADE HIDRÔMETRO']]
            for item in stats['hidrometros_velhos'][:20]:
                hidrometros_velhos_data.append([
                    str(item['matricula']),
                    str(item['nome'])[:25],
                    str(item['quadra']),
                    str(item['hidrometro']),
                    str(item['idade'])
                ])
            hidrometros_velhos_table = Table(hidrometros_velhos_data, colWidths=[3*cm, 5*cm, 2*cm, 3*cm, 2*cm])
            hidrometros_velhos_table.setStyle(TableStyle([
                ('BACKGROUND', (0, 0), (-1, 0), colors.grey),
                ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
                ('GRID', (0, 0), (-1, -1), 1, colors.black)
            ]))
            story.append(hidrometros_velhos_table)
            doc.build(story)
            print(f"PDF gerado: {output_path}")
            return True
        except ImportError:
            QMessageBox.critical(
                self.iface.mainWindow(),
                "Biblioteca Faltando",
                "ReportLab não está instalado. Execute:\npip install reportlab"
            )
            return False
        except Exception as e:
            import traceback
            QMessageBox.critical(
                self.iface.mainWindow(),
                "Erro ao Gerar PDF",
                f"Erro: {str(e)}\n\n{traceback.format_exc()}"
            )
            return False

    def generate_report_from_quadras(self, selected_quadras):
        """Gera o relatório com base nas quadras selecionadas."""
        output_path, _ = QFileDialog.getSaveFileName(
            self.iface.mainWindow(),
            "Salvar Relatório PDF",
            f"Relatorio_DMA_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf",
            "PDF Files (*.pdf)"
        )
        if not output_path:
            return
        try:
            stats = self.calculate_quadra_statistics(selected_quadras)
        except Exception as e:
            import traceback
            QMessageBox.critical(
                self.iface.mainWindow(),
                "Erro ao Calcular",
                f"{str(e)}\n\n{traceback.format_exc()}"
            )
            return
        if self.generate_pdf_report(stats, output_path):
            QMessageBox.information(
                self.iface.mainWindow(),
                "Sucesso",
                f"Relatório gerado:\n{output_path}"
            )
            webbrowser.open('file://' + output_path)

    def run(self):
        """Run method that performs all the real work"""
        if not self.load_layers():
            return
        self.dialog.show()
