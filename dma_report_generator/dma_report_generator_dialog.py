# -*- coding: utf-8 -*-
"""
DMA Report Generator Dialog
"""
import os
from qgis.PyQt import uic, QtWidgets, QtCore
from qgis.core import QgsProject, QgsVectorLayer, QgsFeatureRequest, QgsGeometry
from qgis.PyQt.QtWidgets import QMessageBox

FORM_CLASS, _ = uic.loadUiType(os.path.join(
    os.path.dirname(__file__), 'dma_report_generator_dialog_base.ui'))

class DMAReportGeneratorDialog(QtWidgets.QDialog, FORM_CLASS):
    def __init__(self, iface, parent=None, plugin=None):
        """Constructor."""
        super(DMAReportGeneratorDialog, self).__init__(parent)
        self.iface = iface
        self.plugin = plugin
        self.setupUi(self)

        # Cria um QLineEdit para pesquisa
        self.dmaSearchLineEdit = QtWidgets.QLineEdit(self)
        self.dmaSearchLineEdit.setPlaceholderText("Pesquisar DMA...")

        # Adiciona o QLineEdit ao layout principal
        layout = self.layout()
        if layout:
            layout.insertWidget(0, self.dmaSearchLineEdit)
        else:
            # Se não houver layout, cria um novo
            layout = QtWidgets.QVBoxLayout(self)
            layout.addWidget(self.dmaSearchLineEdit)
            layout.addWidget(self.dmaComboBox)

        # Conecta o sinal textChanged do QLineEdit à função de filtro
        self.dmaSearchLineEdit.textChanged.connect(self.filter_dma_list)

        # Lista completa de DMAs
        self.all_dma_names = []

        self.dma_layer = None
        self.quadra_layer = None
        self.load_layers()
        self.load_dma_list()

    def filter_dma_list(self, text):
        """Filtra a lista de DMAs no QComboBox com base no texto digitado."""
        filtered_names = [name for name in self.all_dma_names if text.lower() in name.lower()]

        # Atualiza o QComboBox com os itens filtrados
        self.dmaComboBox.clear()
        self.dmaComboBox.addItems(filtered_names)

    def load_layers(self):
        """Carrega as camadas de DMA e Quadra."""
        project = QgsProject.instance()
        for layer in project.mapLayers().values():
            if isinstance(layer, QgsVectorLayer):
                if layer.name().lower() == 'v_edit_dma':
                    self.dma_layer = layer
                elif layer.name().lower() == 'quadra':
                    self.quadra_layer = layer
        if not self.dma_layer or not self.quadra_layer:
            QMessageBox.warning(
                self,
                "Camadas Faltando",
                "Camadas 'v_edit_dma' ou 'Quadra' não encontradas!"
            )
            self.reject()

    def load_dma_list(self):
        """Carrega a lista de DMAs no QComboBox."""
        if not self.dma_layer:
            QMessageBox.warning(self, "Erro", "Camada de DMA não encontrada!")
            return

        dma_names = set()
        for feature in self.dma_layer.getFeatures():
            dma_name = feature['name']  # Usando a coluna 'name' conforme a tabela
            dma_names.add(dma_name)

        # Ordena a lista de nomes de DMA
        self.all_dma_names = sorted(dma_names)

        # Adiciona os itens ao QComboBox
        self.dmaComboBox.clear()
        self.dmaComboBox.addItems(self.all_dma_names)

    def on_dma_selected(self, index):
        """Marca o DMA selecionado no mapa."""
        selected_dma_name = self.dmaComboBox.currentText()
        if not selected_dma_name:
            return
        selected_dma_features = self.get_dma_features_by_name(selected_dma_name)
        if not selected_dma_features:
            QMessageBox.warning(self, "Erro", "Nenhum DMA encontrado com o nome selecionado.")
            return
        # Limpa a seleção atual
        self.dma_layer.removeSelection()
        # Seleciona o DMA no mapa
        dma_ids = [feature.id() for feature in selected_dma_features]
        self.dma_layer.selectByIds(dma_ids)
        # Centraliza o mapa no DMA selecionado
        if selected_dma_features:
            self.iface.mapCanvas().setExtent(selected_dma_features[0].geometry().boundingBox())
            self.iface.mapCanvas().refresh()

    def accept(self):
        """Executa a seleção espacial e gera o relatório."""
        selected_dma_name = self.dmaComboBox.currentText()
        if not selected_dma_name:
            QMessageBox.warning(self, "Seleção Inválida", "Selecione um DMA.")
            return
        selected_dma_features = self.get_dma_features_by_name(selected_dma_name)
        if not selected_dma_features:
            QMessageBox.warning(self, "Erro", "Nenhum DMA encontrado com o nome selecionado.")
            return
        selected_quadras = self.get_quadras_in_dma(selected_dma_features)
        if not selected_quadras:
            QMessageBox.warning(self, "Nenhuma Quadra", "Nenhuma quadra encontrada na área DMA selecionada.")
            return
        self.plugin.generate_report_from_quadras(selected_quadras)
        self.close()

    def get_dma_features_by_name(self, dma_name):
        """Retorna as features DMA com base no nome."""
        if not self.dma_layer:
            return []
        request = QgsFeatureRequest().setFilterExpression(f"\"name\" = '{dma_name}'")
        return list(self.dma_layer.getFeatures(request))

    def get_quadras_in_dma(self, dma_features):
        """Retorna todas as quadras que intersectam as áreas DMA selecionadas."""
        if not self.quadra_layer or not dma_features:
            return []
        quadras = []
        for dma in dma_features:
            dma_geom = dma.geometry()
            request = QgsFeatureRequest().setFilterExpression(
                f"intersects($geometry, geom_from_wkt('{dma_geom.asWkt()}'))"
            )
            quadras.extend(list(self.quadra_layer.getFeatures(request)))
        return quadras
