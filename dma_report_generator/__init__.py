# -*- coding: utf-8 -*-

def classFactory(iface):
    from .dma_report_generator import DMAReportGenerator
    return DMAReportGenerator(iface)
